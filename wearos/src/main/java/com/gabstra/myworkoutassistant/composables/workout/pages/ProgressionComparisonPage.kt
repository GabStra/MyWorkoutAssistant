package com.gabstra.myworkoutassistant.composables.workout.pages

import com.gabstra.myworkoutassistant.composables.*

import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.wear.compose.material3.CircularProgressIndicator
import androidx.wear.compose.material3.MaterialTheme
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.data.AppViewModel
import com.gabstra.myworkoutassistant.data.HapticsViewModel
import com.gabstra.myworkoutassistant.shared.SetHistory
import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.Orange
import com.gabstra.myworkoutassistant.shared.equipments.Equipment
import com.gabstra.myworkoutassistant.shared.setdata.BodyWeightSetData
import com.gabstra.myworkoutassistant.shared.setdata.EnduranceSetData
import com.gabstra.myworkoutassistant.shared.setdata.SetData
import com.gabstra.myworkoutassistant.shared.setdata.SetSubCategory
import com.gabstra.myworkoutassistant.shared.setdata.TimedDurationSetData
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import com.gabstra.myworkoutassistant.shared.sets.BodyWeightSet
import com.gabstra.myworkoutassistant.shared.sets.EnduranceSet
import com.gabstra.myworkoutassistant.shared.sets.RestSet
import com.gabstra.myworkoutassistant.shared.sets.TimedDurationSet
import com.gabstra.myworkoutassistant.shared.sets.WeightSet
import com.gabstra.myworkoutassistant.shared.utils.SimpleSet
import com.gabstra.myworkoutassistant.shared.viewmodels.ProgressionState
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutState
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.workoutcomponents.LoadHistoryPolicy
import android.content.Context
import androidx.compose.runtime.DisposableEffect
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.tooling.preview.Preview
import com.gabstra.myworkoutassistant.data.HapticsHelper
import com.gabstra.myworkoutassistant.presentation.theme.MyWorkoutAssistantTheme
import com.gabstra.myworkoutassistant.preview.WearPreviewDevices
import com.gabstra.myworkoutassistant.preview.createPreviewWorkoutStateMachine
import com.gabstra.myworkoutassistant.screens.setCurrentWorkoutState
import com.gabstra.myworkoutassistant.screens.setFieldValue
import com.gabstra.myworkoutassistant.shared.ProgressionMode
import com.gabstra.myworkoutassistant.shared.Workout
import com.gabstra.myworkoutassistant.shared.WorkoutStore
import com.gabstra.myworkoutassistant.shared.equipments.Barbell
import com.gabstra.myworkoutassistant.shared.equipments.Plate
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.time.LocalDate
import java.time.LocalDateTime
import java.util.UUID

private fun isWorkSet(set: com.gabstra.myworkoutassistant.shared.sets.Set): Boolean = when (set) {
    is RestSet -> false
    is WeightSet -> set.subCategory == SetSubCategory.WorkSet
    is BodyWeightSet -> set.subCategory == SetSubCategory.WorkSet
    is EnduranceSet, is TimedDurationSet, is com.gabstra.myworkoutassistant.shared.sets.RunningSet -> true
    is com.gabstra.myworkoutassistant.shared.sets.WeightedEffortSet -> true
}

internal fun canCompareProgressionSetData(before: SetData?, after: SetData?): Boolean = when {
    before is WeightSetData && after is WeightSetData -> true
    before is BodyWeightSetData && after is BodyWeightSetData -> true
    before is EnduranceSetData && after is EnduranceSetData -> true
    before is TimedDurationSetData && after is TimedDurationSetData -> true
    else -> false
}

internal fun canShowProgressionComparison(
    before: SetData?,
    after: SetData?,
    hasCompletedCurrentSet: Boolean,
    loadHistoryPolicy: LoadHistoryPolicy,
): Boolean = canCompareProgressionSetData(before, after) &&
    (hasCompletedCurrentSet || loadHistoryPolicy == LoadHistoryPolicy.PRESCRIBED_WEIGHT ||
        after is TimedDurationSetData || after is EnduranceSetData)

internal fun buildHistoricalComparisonStates(
    templateStates: List<WorkoutState.Set>,
    histories: List<SetHistory>,
): List<WorkoutState.Set> {
    val historyBySetId = histories.associateBy { it.setId }
    return templateStates.mapNotNull { templateState ->
        val history = historyBySetId[templateState.set.id]
        val historicalSetData = history?.setData ?: templateState
            .takeIf { !it.hasNoHistory }
            ?.historicalSetData
            ?: return@mapNotNull null
        templateState.copy(
            previousSetData = null,
            currentSetDataState = mutableStateOf(historicalSetData),
            historicalSetData = historicalSetData,
            hasNoHistory = false,
            startTime = history?.startTime ?: templateState.startTime,
            skipped = history?.skipped ?: templateState.skipped,
            equipmentId = history?.equipmentIdSnapshot ?: templateState.equipmentId,
            hasBeenExecuted = true,
        )
    }
}

@Composable
fun ProgressionComparisonPage(
    viewModel: AppViewModel,
    hapticsViewModel: HapticsViewModel,
    exercise: Exercise,
    state: WorkoutState.Set,
    isPageVisible: Boolean = true
) {
    val progressionData = remember(exercise.id) {
        viewModel.exerciseProgressionByExerciseId[exercise.id]
    }

    val progressionState = progressionData?.second
    val noChangeText = stringResource(R.string.components_no_change)
    val progressionContextLabel = when (progressionState) {
        ProgressionState.PROGRESS -> null
        ProgressionState.RETRY -> stringResource(R.string.components_progression_repeat)
        ProgressionState.DELOAD -> stringResource(R.string.components_progression_deload)
        ProgressionState.FAILED -> stringResource(R.string.components_progression_failed)
        null -> null
    }

    // Memoize previous set states - only compute once per exercise
    val previousSetStates = remember(exercise.id) {
        mutableStateOf<List<WorkoutState.Set>>(emptyList())
    }
    
    // Loading is per exercise, never keyed on visibility: the pager keeps neighbouring pages
    // composed, so re-arming the loader on every visibility change made the comparison content
    // disappear into a spinner while the page was still sliding out (false content flash).
    var isLoading by remember(exercise.id) { mutableStateOf(true) }
    var hasLoaded by remember(exercise.id) { mutableStateOf(false) }

    // Load previous sets once per exercise, only while the page is visible so off-screen pages do
    // no history work. A completed attempt (even when there is no history) is cached; a cancelled
    // attempt (page scrolled away mid-load) is retried on the next visibility.
    LaunchedEffect(exercise.id, isPageVisible) {
        if (!isPageVisible) return@LaunchedEffect
        if (hasLoaded) {
            isLoading = false
            return@LaunchedEffect
        }
        isLoading = true
        try {
            withContext(Dispatchers.IO) {
                val lastSessionWorkout = viewModel.lastSessionWorkout
                if (lastSessionWorkout != null) {
                    val lastSessionExercise =
                        (lastSessionWorkout.workoutComponents.filterIsInstance<Exercise>() +
                                lastSessionWorkout.workoutComponents.filterIsInstance<com.gabstra.myworkoutassistant.shared.workoutcomponents.Superset>()
                                    .flatMap { it.exercises })
                            .find { it.id == exercise.id }

                    if (lastSessionExercise != null) {
                        val templateStates = viewModel.createStatesFromExercise(lastSessionExercise)
                            .filterIsInstance<WorkoutState.Set>()
                            .filter { isWorkSet(it.set) }
                            .distinctBy { it.set.id }
                        previousSetStates.value = buildHistoricalComparisonStates(
                            templateStates = templateStates,
                            histories = viewModel.getAllSetHistoriesByExerciseId(exercise.id),
                        )
                    }
                }
            }
            hasLoaded = true
        } finally {
            isLoading = false
        }
    }

    // Get progression sets from current exercise states (work sets only)
    val progressionSetStates = remember(exercise.id) {
        viewModel.getAllExerciseWorkoutStates(exercise.id)
            .filter { isWorkSet(it.set) }
            .distinctBy { it.set.id }
    }

    // Current work-set index (for comparison row and "Set: X/Y")
    val setIndex = remember(state.set.id, progressionSetStates) {
        progressionSetStates.indexOfFirst { it.set.id == state.set.id }.takeIf { it >= 0 } ?: 0
    }

    // Set index state for navigation
    var currentSetIndex by remember(exercise.id, setIndex) { mutableIntStateOf(setIndex) }
    val maxSets by remember(previousSetStates.value.size, progressionSetStates.size) {
        derivedStateOf {
            maxOf(previousSetStates.value.size, progressionSetStates.size)
        }
    }

    // Reset index when exercise or setIndex changes
    LaunchedEffect(exercise.id, setIndex) {
        currentSetIndex = setIndex
    }

    val colorScheme = MaterialTheme.colorScheme

    // Only a visible, still-loading page shows the loader. An off-screen page keeps rendering
    // its last content so it cannot turn into a spinner mid-swipe.
    if (isPageVisible && isLoading) {
        Column(
            modifier = Modifier.fillMaxSize(),
            verticalArrangement = Arrangement.Center,
            horizontalAlignment = Alignment.CenterHorizontally
        ) {
            CircularProgressIndicator()
            Spacer(Modifier.height(8.dp))
            LoadingText(baseText = stringResource(R.string.page_loading))
        }
        return
    }

    BoxWithConstraints(Modifier.fillMaxSize()) {
        val beforeSetState = previousSetStates.value.getOrNull(currentSetIndex)
        // The displayed row and the delta must read the same live set.
        val afterSetState = if (currentSetIndex == setIndex && isWorkSet(state.set)) {
            state
        } else {
            progressionSetStates.getOrNull(currentSetIndex)
        }

        val beforeSetData = beforeSetState?.currentSetData
        val afterSetData = afterSetState?.currentSetData
        val plannedNextSet = if (progressionState == ProgressionState.PROGRESS) {
            progressionData
                .first
                .sets
                .getOrNull(currentSetIndex)
                ?.let { SimpleSet(it.weight, it.reps) }
        } else {
            null
        }

        val setDifference by remember(
            beforeSetData,
            afterSetData,
            afterSetState?.equipmentId,
            beforeSetState?.equipmentId,
            plannedNextSet,
        ) {
            derivedStateOf {
                val afterEquipment = afterSetState?.equipmentId?.let { viewModel.getEquipmentById(it) }
                val beforeEquipment = beforeSetState?.equipmentId?.let { viewModel.getEquipmentById(it) }
                calculateSetDifference(
                    beforeSetData,
                    afterSetData,
                    afterEquipment ?: beforeEquipment,
                    plannedNextSet = plannedNextSet,
                )
            }
        }
        val differenceText = setDifference.displayText.ifEmpty { noChangeText }
        val comparison = setDifference.comparison
        val hasCompletedCurrentSessionSet =
            currentSetIndex < setIndex || afterSetState?.hasBeenExecuted == true
        val hasValidComparison = canShowProgressionComparison(
            before = beforeSetData,
            after = afterSetData,
            hasCompletedCurrentSet = hasCompletedCurrentSessionSet,
            loadHistoryPolicy = exercise.loadHistoryPolicy,
        )

        val setLabel = progressionSetStates.getOrNull(currentSetIndex)?.let {
            buildSetIdentifier(viewModel, it.exerciseId, it)
        } ?: "${currentSetIndex + 1}"

        val labels = exerciseRowLabels()
        fun comparisonRow(key: String, set: WorkoutState.Set?): ExercisesPageRowModel {
            val values = set?.let {
                buildExercisesPageSetRowTexts(viewModel, it, hasUnconfirmedLoadSelectionForExercise = false, labels)
            }
            val hasReps = exercise.exerciseType == ExerciseType.WEIGHT || exercise.exerciseType == ExerciseType.BODY_WEIGHT
            return ExercisesPageRowModel(
                rowIndex = currentSetIndex,
                key = key,
                contentType = ExercisesPageRowContentType.Set,
                setIdentifier = setLabel,
                setText = setLabel,
                valueText = values?.valueText ?: "-",
                repsText = values?.repsText ?: if (set == null && hasReps) AnnotatedString("-") else null,
            )
        }

        val previous = comparisonRow("previous", beforeSetState)
        val current = comparisonRow("current", afterSetState)
        val style = MaterialTheme.typography.numeralSmall
        val measurer = rememberTextMeasurer()
        val density = LocalDensity.current
        val restFormat = stringResource(R.string.components_rest_row)
        val compact = maxWidth <= 200.dp
        val inset = exerciseRowInset(compact)
        val width = maxWidth - inset * 2
        val short = maxHeight < 130.dp
        val titleHeight = if (short) 16.dp else 22.dp
        val statusHeight = if (short) 16.dp else 20.dp
        val labelHeight = if (short) 12.dp else 16.dp
        val contextHeight = if (progressionContextLabel == null) 0.dp else 13.dp
        val rowHeight = minOf(
            if (short) 22.dp else exerciseRowHeight(compact),
            ((maxHeight - titleHeight - statusHeight - contextHeight) / 2 - labelHeight).coerceAtLeast(16.dp),
        )
        // Fit both rows together so different value lengths cannot shift the columns.
        val fitted = remember(previous, current, setIndex, width, rowHeight, style, measurer, density, restFormat) {
            buildExercisesPageFittedRows(
                ExercisesPagePreparedRows(listOf(previous, current), setIndex, showHeader = false),
                width, rowHeight, style, measurer, density, restFormat,
            )
        }
        Column(
            modifier = Modifier.fillMaxSize().padding(horizontal = inset),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            ScalableText(
                text = stringResource(R.string.components_session_comparison),
                modifier = Modifier.height(titleHeight),
                style = if (short) MaterialTheme.typography.titleSmall else MaterialTheme.typography.titleMedium,
            )
            if (progressionContextLabel != null) {
                ScalableText(
                    text = progressionContextLabel,
                    modifier = Modifier.height(contextHeight),
                    style = MaterialTheme.typography.bodyExtraSmall,
                    minTextSize = 9.sp,
                    color = colorScheme.onSurfaceVariant,
                )
            }

            @Composable
            fun LabeledSet(label: String, row: ExercisesPageRowModel, progress: ProgressState) {
                Spacer(Modifier.weight(1f))
                ScalableText(
                    text = label,
                    modifier = Modifier.height(labelHeight),
                    style = MaterialTheme.typography.bodyExtraSmall,
                    minTextSize = 9.sp,
                    color = colorScheme.onSurfaceVariant,
                )
                MeasuredSetTableRow(row, fitted, progress)
            }

            LabeledSet(stringResource(R.string.components_comparison_previous), previous, ProgressState.PAST)
            LabeledSet(stringResource(R.string.components_comparison_current), current, ProgressState.CURRENT)
            Spacer(Modifier.weight(1f))
            Row(
                modifier = Modifier.fillMaxWidth().height(statusHeight).padding(horizontal = 8.dp),
                horizontalArrangement = Arrangement.Center,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                if (hasValidComparison && setDifference.displayText.isNotEmpty()) {
                    SetComparisonDeltaIcon(comparison = comparison, iconSize = statusHeight)
                    Spacer(Modifier.width(4.dp))
                }
                ScalableText(
                    text = if (hasValidComparison) differenceText else stringResource(R.string.page_plates_not_available),
                    style = if (short) MaterialTheme.typography.bodySmall.copy(fontSize = 11.sp, lineHeight = 13.sp)
                    else MaterialTheme.typography.bodySmall,
                    minTextSize = 10.sp,
                    color = if (hasValidComparison) colorForSetComparisonSummary(comparison) else colorScheme.onSurfaceVariant,
                )
            }
        }
    }

    // Edge click navigation overlay
    Row(
        modifier = Modifier.fillMaxSize(),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Row(
            modifier = Modifier
                .fillMaxHeight()
                .weight(1f)
                .clickable(
                    enabled = currentSetIndex > 0
                ) {
                    hapticsViewModel.doGentleVibration()
                    currentSetIndex--
                }
                .then(if (maxSets > 1) Modifier else Modifier.alpha(0f)),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.Center
        ) {
            // Left edge - clickable for previous set
        }
        Spacer(
            modifier = Modifier
                .fillMaxHeight()
                .weight(1f)
        )
        Row(
            modifier = Modifier
                .fillMaxHeight()
                .weight(1f)
                .clickable(
                    enabled = currentSetIndex < maxSets - 1
                ) {
                    hapticsViewModel.doGentleVibration()
                    currentSetIndex++
                }
                .then(if (maxSets > 1) Modifier else Modifier.alpha(0f)),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.Center
        ) {
            // Right edge - clickable for next set
        }
    }

}

private data class ProgressionComparisonPreviewFixture(
    val viewModel: AppViewModel,
    val exercise: Exercise,
    val state: WorkoutState.Set,
)

private fun buildProgressionComparisonPreviewFixture(
    context: Context,
    timed: Boolean,
): ProgressionComparisonPreviewFixture {
    val barbellId = UUID.fromString("30000000-0000-0000-0000-000000000001")
    val equipmentId = barbellId.takeUnless { timed }
    val exerciseId = UUID.fromString("30000000-0000-0000-0000-000000000002")
    val workoutId = UUID.fromString("30000000-0000-0000-0000-000000000003")
    val workoutGlobalId = UUID.fromString("30000000-0000-0000-0000-000000000004")
    val setId = UUID.fromString("30000000-0000-0000-0000-000000000005")
    val historyId = UUID.fromString("30000000-0000-0000-0000-000000000006")
    val workoutHistoryId = UUID.fromString("30000000-0000-0000-0000-000000000007")
    val previewTime = LocalDateTime.of(2026, 3, 10, 18, 0)

    val equipment = Barbell(
        id = barbellId,
        name = "Olympic Barbell",
        availablePlates = listOf(
            Plate(20.0, 40.0),
            Plate(10.0, 30.0),
            Plate(5.0, 20.0),
            Plate(2.5, 15.0),
        ),
        sleeveLength = 200,
        barWeight = 20.0,
    )
    val exercise = Exercise(
        id = exerciseId,
        enabled = true,
        name = if (timed) "Plank" else "Bench Press Comparison",
        notes = "",
        sets = if (timed) {
            listOf(TimedDurationSet(setId, 60_000, autoStart = false, autoStop = true))
        } else listOf(
            WeightSet(
                id = setId,
                reps = 9,
                weight = 85.0,
                subCategory = SetSubCategory.WorkSet,
            )
        ),
        exerciseType = if (timed) ExerciseType.COUNTDOWN else ExerciseType.WEIGHT,
        minReps = 6,
        maxReps = 12,
        lowerBoundMaxHRPercent = null,
        upperBoundMaxHRPercent = null,
        equipmentId = equipmentId,
        bodyWeightPercentage = null,
        generateWarmUpSets = false,
        progressionMode = ProgressionMode.DOUBLE_PROGRESSION,
    )
    val previousWorkout = Workout(
        id = workoutId,
        name = "Previous Bench Session",
        description = "",
        workoutComponents = listOf(
            exercise.copy(
                sets = listOf(
                    WeightSet(
                        id = setId,
                        reps = 8,
                        weight = 82.5,
                        subCategory = SetSubCategory.WorkSet,
                    )
                )
            )
        ),
        order = 0,
        creationDate = LocalDate.of(2026, 3, 10),
        globalId = workoutGlobalId,
        type = 0,
    )
    val currentState = WorkoutState.Set(
        exerciseId = exerciseId,
        set = exercise.sets.first(),
        setIndex = 0u,
        previousSetData = null,
        currentSetDataState = mutableStateOf(
            if (timed) TimedDurationSetData(60_000, 0, autoStart = false, autoStop = true)
            else WeightSetData(
                actualReps = 9,
                actualWeight = 85.0,
                volume = 85.0 * 9,
                subCategory = SetSubCategory.WorkSet,
            )
        ),
        hasNoHistory = false,
        skipped = false,
        currentBodyWeight = 75.0,
        streak = 0,
        progressionState = null,
        isWarmupSet = false,
        equipmentId = equipmentId,
        hasBeenExecuted = true,
    )
    val previousHistory = SetHistory(
        id = historyId,
        workoutHistoryId = workoutHistoryId,
        exerciseId = exerciseId,
        equipmentIdSnapshot = equipmentId,
        setId = setId,
        order = 1u,
        startTime = previewTime,
        endTime = previewTime.plusMinutes(1),
        setData = if (timed) TimedDurationSetData(45_000, 0, autoStart = false, autoStop = true)
        else WeightSetData(
            actualReps = 8,
            actualWeight = 82.5,
            volume = 82.5 * 8,
            subCategory = SetSubCategory.WorkSet,
        ),
        skipped = false,
        executionSequence = 0u,
    )

    val viewModel = AppViewModel()
    // createStatesFromExercise (invoked by the real page) reads the production exercise-info
    // DAO, so seed only that dependency from the preview context. No history/network lookup is
    // performed for the previous set: it is supplied directly below.
    viewModel.initExerciseInfoDao(context.applicationContext)
    viewModel.exercisesById = mapOf(exerciseId to exercise)
    viewModel.workoutStore = WorkoutStore(
        workouts = listOf(previousWorkout),
        equipments = listOf(equipment),
        birthDateYear = 1990,
        weightKg = 75.0,
        progressionPercentageAmount = 0.0,
    )
    viewModel.lastSessionWorkout = previousWorkout
    viewModel.latestSetHistoriesByExerciseId[exerciseId] = listOf(previousHistory)
    setFieldValue(
        viewModel,
        "stateMachine",
        createPreviewWorkoutStateMachine(
            states = listOf(currentState),
            timeProvider = { previewTime },
            startIndex = 0,
        ),
    )
    setCurrentWorkoutState(viewModel, currentState)

    return ProgressionComparisonPreviewFixture(
        viewModel = viewModel,
        exercise = exercise,
        state = currentState,
    )
}

/**
 * Deterministic Wear preview of the real [ProgressionComparisonPage].
 *
 * The page still performs its own production history/comparison work through the real
 * [AppViewModel]; the fixture only supplies fixed previous-session inputs and a fixed clock.
 * The surrounding safe-area box mirrors the production pager bounds used by ExerciseScreen and
 * RestScreen rather than redrawing any page content.
 */
@Preview(
    name = "Progression comparison [Watch4 40mm]",
    device = WearPreviewDevices.GALAXY_WATCH4_40MM,
    showBackground = true,
    backgroundColor = 0xFF000000,
)
@Preview(
    name = "Progression comparison [Watch7 44mm]",
    device = WearPreviewDevices.GALAXY_WATCH7_44MM,
    showBackground = true,
    backgroundColor = 0xFF000000,
)
@Composable
private fun ProgressionComparisonPagePreview() = ComparisonPreviewContent(timed = false)

@Preview(name = "Timed comparison [Watch4]", device = WearPreviewDevices.GALAXY_WATCH4_40MM, showBackground = true)
@Preview(name = "Timed comparison [Watch7]", device = WearPreviewDevices.GALAXY_WATCH7_44MM, showBackground = true)
@Composable
private fun TimedComparisonPreview() = ComparisonPreviewContent(timed = true)

@Composable
private fun ComparisonPreviewContent(timed: Boolean) {
    val context = LocalContext.current
    val fixture = remember(context, timed) { buildProgressionComparisonPreviewFixture(context, timed) }
    MyWorkoutAssistantTheme {
        val hapticsViewModel = remember(context) {
            HapticsViewModel(context.applicationContext, HapticsHelper(context.applicationContext))
        }
        DisposableEffect(fixture.viewModel) {
            onDispose { fixture.viewModel.workoutTimerService.unregisterAll() }
        }
        Box(
            modifier = Modifier
                .fillMaxSize()
                .background(MaterialTheme.colorScheme.background)
        ) {
            Box(
                modifier = Modifier
                    .fillMaxSize()
                    .padding(WorkoutPagerPageSafeAreaPadding)
                    .clipToBounds()
            ) {
                ProgressionComparisonPage(
                    viewModel = fixture.viewModel,
                    hapticsViewModel = hapticsViewModel,
                    exercise = fixture.exercise,
                    state = fixture.state,
                    isPageVisible = true,
                )
            }
        }
    }
}
