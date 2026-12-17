@file:Suppress("DEPRECATION")

package com.gabstra.myworkoutassistant.screens

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.tooling.preview.Preview
import com.gabstra.myworkoutassistant.preview.WearPreviewDevices
import androidx.compose.ui.unit.dp
import androidx.navigation.NavController
import androidx.wear.compose.foundation.pager.rememberPagerState
import androidx.wear.compose.material3.MaterialTheme
import androidx.wear.compose.material3.Text
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.composables.ControlButtonsVertical
import com.gabstra.myworkoutassistant.composables.WEAR_CONTROL_EDIT_INACTIVITY_TIMEOUT_MILLIS
import com.gabstra.myworkoutassistant.composables.CustomDialogYesOnLongPress
import com.gabstra.myworkoutassistant.composables.CustomHorizontalPager
import com.gabstra.myworkoutassistant.composables.ExerciseIndicator
import com.gabstra.myworkoutassistant.composables.ExerciseNameText
import com.gabstra.myworkoutassistant.composables.HeartRateCircularChart
import com.gabstra.myworkoutassistant.composables.workout.pages.ControlsPage
import com.gabstra.myworkoutassistant.composables.workout.pages.ExercisesPage
import com.gabstra.myworkoutassistant.composables.workout.pages.NotesPage
import com.gabstra.myworkoutassistant.composables.workout.pages.PlatesPage
import com.gabstra.myworkoutassistant.composables.workout.pages.ProgressionComparisonPage
import com.gabstra.myworkoutassistant.composables.PagerPrimaryPageBackHandler
import com.gabstra.myworkoutassistant.composables.SetTableRow
import com.gabstra.myworkoutassistant.composables.SetValueSection
import com.gabstra.myworkoutassistant.composables.TimeViewer
import com.gabstra.myworkoutassistant.composables.WorkoutPagerLayoutTokens
import com.gabstra.myworkoutassistant.composables.WorkoutPagerPageSafeAreaPadding
import com.gabstra.myworkoutassistant.composables.buildSetIdentifier
import com.gabstra.myworkoutassistant.composables.buildUnilateralSideBadge
import com.gabstra.myworkoutassistant.data.AppViewModel
import com.gabstra.myworkoutassistant.data.HapticsHelper
import com.gabstra.myworkoutassistant.data.HapticsViewModel
import com.gabstra.myworkoutassistant.presentation.theme.MyWorkoutAssistantTheme
import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.equipments.EquipmentType
import com.gabstra.myworkoutassistant.shared.setdata.RestSetData
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import com.gabstra.myworkoutassistant.shared.sets.RestSet
import com.gabstra.myworkoutassistant.shared.sets.WeightSet
import com.gabstra.myworkoutassistant.shared.utils.CalibrationHelper
import com.gabstra.myworkoutassistant.shared.workout.state.ProgressionState
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutState
import com.gabstra.myworkoutassistant.preview.createPreviewWorkoutStateMachine
import com.gabstra.myworkoutassistant.shared.workout.timer.WorkoutTimerService
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.google.android.horologist.annotations.ExperimentalHorologistApi
import kotlinx.coroutines.delay
import java.time.LocalDateTime
import java.util.UUID
import kotlin.math.roundToInt

private enum class RestHorizontalPage {
    BUTTONS,
    PLATES,
    REST_TIMER,
    PROGRESSION_COMPARISON,
    NOTES,
    EXERCISES
}

private val REST_PREVIEW_FIXED_NOW: LocalDateTime = LocalDateTime.of(2026, 1, 1, 12, 0)

@OptIn(ExperimentalFoundationApi::class, ExperimentalHorologistApi::class)
@Composable
private fun RestTimerBlock(
    set: RestSet,
    state: WorkoutState.Rest,
    viewModel: AppViewModel,
    hapticsViewModel: HapticsViewModel,
    onTimerEnd: () -> Unit,
    skipConfirmAction: androidx.compose.runtime.MutableState<(() -> Unit)?>,
    restartTimerAction: androidx.compose.runtime.MutableState<(() -> Unit)?>,
    isEditModeState: androidx.compose.runtime.MutableState<Boolean>,
    nextExercise: Exercise,
    initialEditMode: Boolean = false,
    nextSetState: WorkoutState.Set?,
) {
    fun clampRestData(data: RestSetData): RestSetData {
        val normalizedStart = data.startTimer.coerceAtLeast(0)
        val normalizedEnd = data.endTimer.coerceIn(0, normalizedStart)
        return if (normalizedStart == data.startTimer && normalizedEnd == data.endTimer) {
            data
        } else {
            data.copy(startTimer = normalizedStart, endTimer = normalizedEnd)
        }
    }

    var currentSetData by remember(set.id) { mutableStateOf(state.currentSetData as RestSetData) }
    var currentSeconds by remember(set.id) { mutableIntStateOf(currentSetData.endTimer) }
    var amountToWait by remember(set.id) { mutableIntStateOf(currentSetData.startTimer) }
    val timerUiState by remember(viewModel.workoutTimerService, set.id) {
        viewModel.workoutTimerService.timerUiState(set.id)
    }.collectAsState(initial = null)
    var isTimerInEditMode by remember { mutableStateOf(initialEditMode) }
    var wasTimerRunningBeforeEditMode by remember(set.id) { mutableStateOf(false) }
    var editInitialSeconds by remember(set.id) { mutableIntStateOf(currentSeconds) }
    var editInitialAmountToWait by remember(set.id) { mutableIntStateOf(amountToWait) }
    var lastInteractionTime by remember { mutableLongStateOf(System.currentTimeMillis()) }
    val isPaused by viewModel.isPaused
    val restHrvRmssdMs by viewModel.restHrvRmssdMs

    isEditModeState.value = isTimerInEditMode

    fun registerRestTimer() {
        if (state.startTime == null) {
            state.startTime = LocalDateTime.now()
                .minusSeconds((amountToWait - currentSeconds).coerceAtLeast(0).toLong())
        }
        if (!viewModel.workoutTimerService.isTimerRegistered(set.id) && currentSeconds > 0) {
            viewModel.workoutTimerService.registerTimer(
                state = state,
                callbacks = WorkoutTimerService.TimerCallbacks(
                    onTimerEnd = {
                        hapticsViewModel.doHardVibrationWithBeep()
                        onTimerEnd()
                    },
                    onTimerEnabled = {},
                    onTimerDisabled = {}
                )
            )
        }
    }

    fun unregisterRestTimer() {
        if (viewModel.workoutTimerService.isTimerRegistered(set.id)) {
            viewModel.workoutTimerService.unregisterTimer(set.id)
        }
    }

    val updateInteractionTime = { lastInteractionTime = System.currentTimeMillis() }

    fun changeBy(deltaSeconds: Int) {
        val newTimerValue = (currentSeconds + deltaSeconds).coerceAtLeast(5)
        if (newTimerValue == currentSeconds) {
            updateInteractionTime()
            return
        }
        amountToWait += newTimerValue - currentSeconds
        currentSeconds = newTimerValue
        hapticsViewModel.doGentleVibration()
        currentSetData = currentSetData.copy(endTimer = currentSeconds)
        updateInteractionTime()
    }

    fun onMinusClick() = changeBy(-5)

    fun onPlusClick() = changeBy(5)

    fun setTimerEditMode(enabled: Boolean) {
        if (isTimerInEditMode == enabled) return
        isTimerInEditMode = enabled
        if (enabled) {
            wasTimerRunningBeforeEditMode = viewModel.workoutTimerService.isTimerRegistered(set.id)
            val syncedSeconds = timerUiState?.displaySeconds ?: currentSetData.endTimer
            currentSeconds = syncedSeconds.coerceAtLeast(0)
            amountToWait = currentSetData.startTimer
            editInitialSeconds = currentSeconds
            editInitialAmountToWait = amountToWait
            currentSetData = clampRestData(currentSetData.copy(startTimer = amountToWait, endTimer = currentSeconds))
            state.currentSetData = currentSetData
            unregisterRestTimer()
            updateInteractionTime()
        } else if (!isPaused && wasTimerRunningBeforeEditMode && currentSeconds > 0) {
            currentSetData = clampRestData(currentSetData.copy(startTimer = amountToWait, endTimer = currentSeconds))
            state.currentSetData = currentSetData
            state.startTime = LocalDateTime.now()
                .minusSeconds((amountToWait - currentSeconds).coerceAtLeast(0).toLong())
            registerRestTimer()
            wasTimerRunningBeforeEditMode = false
        }
    }

    skipConfirmAction.value = {
        unregisterRestTimer()
        state.currentSetData = clampRestData(currentSetData.copy(endTimer = currentSeconds))
        viewModel.closeCustomDialog()
        onTimerEnd()
    }
    restartTimerAction.value = {
        setTimerEditMode(false)
        if (!isPaused && currentSeconds > 0) {
            state.startTime = LocalDateTime.now()
                .minusSeconds((amountToWait - currentSeconds).coerceAtLeast(0).toLong())
            registerRestTimer()
        }
    }

    // Sync from state so recovery RESTART (endTimer = startTimer) is reflected in UI.
    LaunchedEffect(state.currentSetData) {
        val latest = state.currentSetData as? RestSetData ?: return@LaunchedEffect
        currentSetData = latest
        if (!isTimerInEditMode) {
            currentSeconds = latest.endTimer
            amountToWait = latest.startTimer
        }
        if (latest.endTimer == 5) {
            viewModel.lightScreenUp()
        }
    }
    LaunchedEffect(isTimerInEditMode) {
        while (isTimerInEditMode) {
            if (System.currentTimeMillis() - lastInteractionTime > WEAR_CONTROL_EDIT_INACTIVITY_TIMEOUT_MILLIS) {
                setTimerEditMode(false)
            }
            delay(1000)
        }
    }
    LaunchedEffect(set.id, isPaused, isTimerInEditMode, currentSeconds, amountToWait) {
        if (isPaused || isTimerInEditMode || currentSeconds <= 0) {
            unregisterRestTimer()
        } else {
            state.currentSetData = clampRestData(
                currentSetData.copy(startTimer = amountToWait, endTimer = currentSeconds)
            )
            registerRestTimer()
        }
    }

    val timerTextStyle = MaterialTheme.typography.numeralSmall
    val timerHeaderStyle = MaterialTheme.typography.bodySmall

    @Composable
    fun textComposable(seconds: Int, modifier: Modifier = Modifier, style: TextStyle = timerTextStyle) {
        Row(
            modifier = modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.Center
        ) {
            TimeViewer(
                modifier = Modifier.combinedClickable(
                    onClick = {},
                    onLongClick = {
                        setTimerEditMode(!isTimerInEditMode)
                        hapticsViewModel.doGentleVibration()
                    },
                    onDoubleClick = {}
                ),
                seconds = if (isTimerInEditMode) seconds else (timerUiState?.displaySeconds ?: seconds),
                style = style,
                color = MaterialTheme.colorScheme.onBackground,
            )
        }
    }

    if (isTimerInEditMode) {
        Box(
            modifier = Modifier
                .fillMaxSize(),
            contentAlignment = Alignment.Center
        ) {
            ControlButtonsVertical(
                modifier = Modifier
                    .fillMaxSize()
                    .clickable(interactionSource = null, indication = null) { updateInteractionTime() },
                onMinusTap = { onMinusClick() },
                onMinusLongPress = { onMinusClick() },
                onMinusCoarse = { changeBy(-15) },
                onPlusTap = { onPlusClick() },
                onPlusLongPress = { onPlusClick() },
                onPlusCoarse = { changeBy(15) },
                isResetEnabled = currentSeconds != editInitialSeconds || amountToWait != editInitialAmountToWait,
                onCloseClick = { setTimerEditMode(false) },
                onResetClick = {
                    currentSeconds = editInitialSeconds
                    amountToWait = editInitialAmountToWait
                    currentSetData = clampRestData(
                        currentSetData.copy(
                            startTimer = editInitialAmountToWait,
                            endTimer = editInitialSeconds,
                        )
                    )
                    updateInteractionTime()
                    hapticsViewModel.doGentleVibration()
                },
                content = {
                    SetValueSection(
                        label = stringResource(R.string.wear_rest_label),
                        headerStyle = timerHeaderStyle,
                    ) {
                        textComposable(seconds = currentSeconds)
                    }
                }
            )
        }
    }

    val restScreenDescription = stringResource(
        if (isPaused) {
            R.string.wear_rest_screen_description_paused
        } else {
            R.string.wear_rest_screen_description
        }
    )

    Box(
        modifier = Modifier
            .fillMaxSize()
            .semantics { contentDescription = restScreenDescription },
        contentAlignment = Alignment.Center
    ) {
        if (!isTimerInEditMode) {
            Column(
                modifier = Modifier.fillMaxSize(),
                verticalArrangement = Arrangement.Top,
                horizontalAlignment = Alignment.CenterHorizontally
            ) {
                Text(
                    text = stringResource(
                        if (isPaused) R.string.wear_rest_label_paused else R.string.wear_rest_label
                    ),
                    style = timerHeaderStyle,
                    color = if (isPaused) {
                        MaterialTheme.colorScheme.primary
                    } else {
                        MaterialTheme.colorScheme.onBackground
                    },
                    maxLines = 1,
                )
                Spacer(modifier = Modifier.height(2.5.dp))
                textComposable(seconds = currentSeconds)
                if (restHrvRmssdMs != null) {
                    Spacer(modifier = Modifier.height(2.5.dp))
                    Column(horizontalAlignment = Alignment.CenterHorizontally) {
                        restHrvRmssdMs?.let { hrvMs ->
                            Text(
                                text = stringResource(R.string.wear_hrv_value, hrvMs.roundToInt()),
                                style = timerHeaderStyle,
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                                maxLines = 1,
                            )
                        }
                    }
                }
                Spacer(modifier = Modifier.height(15.dp))
                Text(
                    text = stringResource(R.string.page_exercises_up_next),
                    style = timerHeaderStyle,
                    color = MaterialTheme.colorScheme.primary
                )
                Spacer(modifier = Modifier.height(2.5.dp))
                ExerciseNameText(
                    text = nextExercise.name,
                    modifier = Modifier.fillMaxWidth().padding(horizontal = 15.dp),
                    style = MaterialTheme.typography.titleLarge.copy(fontWeight = FontWeight.SemiBold),
                    textAlign = TextAlign.Center
                )
                Spacer(modifier = Modifier.height(5.dp))
                if (nextSetState != null) {
                    UpcomingSetPreview(
                        viewModel = viewModel,
                        hapticsViewModel = hapticsViewModel,
                        exercise = nextExercise,
                        setState = nextSetState
                    )
                }
            }
        }
    }
}

@Composable
private fun UpcomingSetPreview(
    viewModel: AppViewModel,
    hapticsViewModel: HapticsViewModel,
    exercise: Exercise,
    setState: WorkoutState.Set,
) {
    val useWeightHeader = exercise.exerciseType == ExerciseType.WEIGHT ||
        exercise.exerciseType == ExerciseType.BODY_WEIGHT
    val borderColor: Color = MaterialTheme.colorScheme.primary.copy(alpha = 0.5f)
    val textColor = borderColor

    val rowShape = RoundedCornerShape(25)
    val sideBadge = if (setState.isUnilateral) {
        buildUnilateralSideBadge(
            sideIndex = viewModel.getUnilateralSideIndex(setState),
            intraSetTotal = setState.intraSetTotal
        )
    } else {
        null
    }

    Column(
        modifier = Modifier.fillMaxWidth().padding(horizontal = 25.dp),
        verticalArrangement = Arrangement.spacedBy(2.5.dp)
    ) {
        //ExerciseSetsTableHeader(useWeightHeader = useWeightHeader)
        val rowModifier = Modifier
            .height(25.dp)
            .border(BorderStroke(1.dp, borderColor), rowShape)

        SetTableRow(
            modifier = rowModifier,
            hapticsViewModel = hapticsViewModel,
            viewModel = viewModel,
            setState = setState,
            setIdentifier = buildSetIdentifier(
                viewModel = viewModel,
                exerciseId = setState.exerciseId,
                setState = setState
            ),
            sideBadge = sideBadge,
            index = 0,
            isCurrentSet = true,
            textColor = textColor,
            hasUnconfirmedLoadSelectionForExercise = CalibrationHelper.hasUnconfirmedLoadSelectionForExercise(
                allWorkoutStates = viewModel.allWorkoutStates,
                exerciseId = setState.exerciseId
            )
        )
    }
}

@OptIn(ExperimentalFoundationApi::class, ExperimentalHorologistApi::class)
@Composable
fun RestScreen(
    viewModel: AppViewModel,
    hapticsViewModel: HapticsViewModel,
    state: WorkoutState.Rest,
    hearthRateChart: @Composable (Modifier) -> Unit,
    onBeforeGoHome: (() -> Unit)? = null,
    onTimerEnd: () -> Unit,
    navController: NavController,
    initialRestTimerEditMode: Boolean = false,
) {
    if (state.awaitingRepeatChoice) {
        CustomDialogYesOnLongPress(
            show = true,
            title = stringResource(R.string.wear_repeat_rest_title),
            message = stringResource(R.string.wear_repeat_rest_message),
            handleYesClick = {
                hapticsViewModel.doGentleVibration()
                state.repeatRest()
                viewModel.reEvaluateDimmingForCurrentState()
            },
            handleNoClick = {
                hapticsViewModel.doGentleVibration()
                onTimerEnd()
            },
            onVisibilityChange = { if (it) viewModel.setDimming(false) }
        )
        return
    }

    val set = state.set as RestSet
    val showSkipDialog by viewModel.isCustomDialogOpen.collectAsState()
    val skipConfirmAction = remember { mutableStateOf<(() -> Unit)?>(null) }
    val restartTimerAction = remember { mutableStateOf<(() -> Unit)?>(null) }
    val isEditModeState = remember { mutableStateOf(false) }

    val resolvedNextSetState = remember(state.set.id, state.nextState) {
        (state.nextState as? WorkoutState.Set) ?: viewModel.getFirstSetStateAfterCurrent()
    }
    val exerciseIdFromNext = resolvedNextSetState?.exerciseId ?: state.exerciseId
    val nextExercise = remember(exerciseIdFromNext) {
        val exerciseId = exerciseIdFromNext
        if (exerciseId != null) {
            viewModel.exercisesById[exerciseId]!!
        } else {
            viewModel.exercisesById.values.firstOrNull()
                ?: throw IllegalStateException("No exercises available")
        }
    }

    val exerciseIdForPages = resolvedNextSetState?.exerciseId ?: state.exerciseId
    val exerciseForPages = remember(exerciseIdForPages) {
        val exerciseId = exerciseIdForPages
        if (exerciseId != null) {
            viewModel.exercisesById[exerciseId]!!
        } else {
            viewModel.exercisesById.values.firstOrNull()
                ?: throw IllegalStateException("No exercises available")
        }
    }
    val equipment = remember(exerciseForPages) { exerciseForPages.equipmentId?.let { viewModel.getEquipmentById(it) } }
    val showPlatesPage = remember(exerciseForPages, equipment) {
        equipment != null &&
            equipment.type == EquipmentType.BARBELL &&
            (exerciseForPages.exerciseType == ExerciseType.WEIGHT || exerciseForPages.exerciseType == ExerciseType.BODY_WEIGHT)
    }
    val showProgressionComparisonPage = remember(exerciseForPages) {
        !exerciseForPages.requiresLoadCalibration &&
            viewModel.exerciseProgressionByExerciseId.containsKey(exerciseForPages.id) &&
            viewModel.lastSessionWorkout != null &&
            ((viewModel.lastSessionWorkout!!.workoutComponents.filterIsInstance<Exercise>() +
                viewModel.lastSessionWorkout!!.workoutComponents
                    .filterIsInstance<com.gabstra.myworkoutassistant.shared.workoutcomponents.Superset>()
                    .flatMap { it.exercises }).any { it.id == exerciseForPages.id })
    }
    val showNotesPage = remember(exerciseForPages) { exerciseForPages.notes.isNotEmpty() }

    val horizontalPageTypes = remember(showPlatesPage, showProgressionComparisonPage, showNotesPage) {
        mutableListOf<RestHorizontalPage>().apply {
            add(RestHorizontalPage.BUTTONS)
            if (showPlatesPage) add(RestHorizontalPage.PLATES)
            add(RestHorizontalPage.REST_TIMER)
            //if (showProgressionComparisonPage) add(RestHorizontalPage.PROGRESSION_COMPARISON)
            //if (showNotesPage) add(RestHorizontalPage.NOTES)
            add(RestHorizontalPage.EXERCISES)
        }
    }

    val restTimerPageIndex = remember(horizontalPageTypes) {
        horizontalPageTypes.indexOf(RestHorizontalPage.REST_TIMER)
    }
    val restPlatesPageIndex = remember(horizontalPageTypes) {
        horizontalPageTypes.indexOf(RestHorizontalPage.PLATES)
    }
    val restProgressionPageIndex = remember(horizontalPageTypes) {
        horizontalPageTypes.indexOf(RestHorizontalPage.PROGRESSION_COMPARISON)
    }
    val exercisesPageIndex = remember(horizontalPageTypes) {
        horizontalPageTypes.indexOf(RestHorizontalPage.EXERCISES)
    }

    val horizontalPagerState = rememberPagerState(
        initialPage = restTimerPageIndex,
        pageCount = { horizontalPageTypes.size }
    )
    var selectedExercise by remember(exerciseForPages.id) { mutableStateOf(exerciseForPages) }
    var selectedRestPageId by remember(state.set.id, exerciseForPages.id) {
        mutableStateOf(if (state.exerciseId == null) state.set.id else null)
    }
    val setStateForPages = resolvedNextSetState
    val nextState = state.nextState
    val indicatorStateOverride = remember(state, nextState, resolvedNextSetState) {
        if (state.exerciseId == null) {
            resolvedNextSetState ?: nextState ?: state
        } else {
            state
        }
    }

    LaunchedEffect(set.id) {
        if (horizontalPagerState.currentPage != restTimerPageIndex) {
            horizontalPagerState.scrollToPage(restTimerPageIndex)
        }
    }
    LaunchedEffect(horizontalPagerState.currentPage, restTimerPageIndex) {
        viewModel.setRestTimerPageVisibility(horizontalPagerState.currentPage == restTimerPageIndex)
    }
    DisposableEffect(Unit) {
        onDispose {
            viewModel.setRestTimerPageVisibility(true)
        }
    }

    LaunchedEffect(horizontalPagerState.currentPage) {
        val isOnRestPlatesPage = restPlatesPageIndex >= 0 &&
            horizontalPagerState.currentPage == restPlatesPageIndex
        if (isOnRestPlatesPage) viewModel.setDimming(false) else viewModel.reEvaluateDimmingForCurrentState()

        if (horizontalPagerState.currentPage != exercisesPageIndex) {
            selectedExercise = exerciseForPages
            selectedRestPageId = if (state.exerciseId == null) state.set.id else null
        }
    }

    Box(modifier = Modifier.fillMaxSize()) {
        CustomHorizontalPager(
            modifier = Modifier.fillMaxSize(),
            pagerState = horizontalPagerState,
            userScrollEnabled = !isEditModeState.value,
            animatePages = false,
            pageOverlay = { pageIndex ->
                if (horizontalPageTypes[pageIndex] == RestHorizontalPage.REST_TIMER) {
                    hearthRateChart(Modifier.fillMaxSize())
                    if (nextState != null) {
                        ExerciseIndicator(
                            viewModel = viewModel,
                            modifier = Modifier.fillMaxSize(),
                            currentStateOverride = indicatorStateOverride,
                            selectedExerciseId = selectedExercise.id
                        )
                    }
                }
            }
        ) { pageIndex ->
            val pageModifier = Modifier
                .fillMaxSize()
                .padding(WorkoutPagerPageSafeAreaPadding)
                .clipToBounds()
            when (horizontalPageTypes[pageIndex]) {
                RestHorizontalPage.BUTTONS -> {
                    if (setStateForPages != null) {
                        ControlsPage(setStateForPages, viewModel, hapticsViewModel, navController, onBeforeGoHome)
                    }
                }

                RestHorizontalPage.PLATES -> {
                    if (setStateForPages != null && equipment != null) {
                        // The plates page has no heart-rate overlay or bottom indicator ring,
                        // so reserving HorizontalPagerBottomContentPadding (40dp) here only
                        // shrinks the barbell guide. Mirror the exercise host, which keeps the
                        // top safe area but leaves just the indicator spacing at the bottom.
                        Box(
                            modifier = Modifier
                                .fillMaxSize()
                                .padding(
                                    top = WorkoutPagerPageSafeAreaPadding.calculateTopPadding(),
                                    bottom = WorkoutPagerLayoutTokens.BottomIndicatorSpacing,
                                )
                                .clipToBounds()
                        ) {
                            PlatesPage(setStateForPages, equipment, hapticsViewModel, viewModel)
                        }
                    }
                }

                RestHorizontalPage.REST_TIMER -> {
                    Box(modifier = pageModifier) {
                        Box(
                            modifier = Modifier
                                .fillMaxSize()
                                .padding(horizontal = WorkoutPagerLayoutTokens.OverlayContentHorizontalPadding)
                        ) {
                            RestTimerBlock(
                                set = set,
                                state = state,
                                viewModel = viewModel,
                                hapticsViewModel = hapticsViewModel,
                                onTimerEnd = onTimerEnd,
                                skipConfirmAction = skipConfirmAction,
                                restartTimerAction = restartTimerAction,
                                isEditModeState = isEditModeState,
                                nextExercise = nextExercise,
                                nextSetState = setStateForPages,
                                initialEditMode = initialRestTimerEditMode,
                            )
                        }
                    }
                }

                RestHorizontalPage.PROGRESSION_COMPARISON -> {
                    if (setStateForPages != null) {
                        Box(modifier = pageModifier) {
                            ProgressionComparisonPage(
                                viewModel = viewModel,
                                hapticsViewModel = hapticsViewModel,
                                exercise = exerciseForPages,
                                state = setStateForPages,
                                isPageVisible = horizontalPagerState.currentPage == restProgressionPageIndex &&
                                    !horizontalPagerState.isScrollInProgress
                            )
                        }
                    }
                }

                RestHorizontalPage.NOTES -> {
                    Box(modifier = pageModifier) {
                        NotesPage(exerciseForPages.notes)
                    }
                }

                RestHorizontalPage.EXERCISES -> {
                    if (nextState != null) {
                        ExercisesPage(
                            selectedExercise = selectedExercise,
                            selectedRestPageId = selectedRestPageId,
                            workoutState = state,
                            viewModel = viewModel,
                            hapticsViewModel = hapticsViewModel,
                            currentExercise = exerciseForPages,
                            onPageSelected = { exercise, restPageId ->
                                selectedExercise = exercise
                                selectedRestPageId = restPageId
                            }
                        )
                    }
                }
            }
        }

        PagerPrimaryPageBackHandler(
            pagerState = horizontalPagerState,
            primaryPageIndex = restTimerPageIndex,
        )
    }

    CustomDialogYesOnLongPress(
        show = showSkipDialog,
        title = stringResource(R.string.wear_skip_rest_title),
        message = stringResource(R.string.wear_skip_rest_message),
        handleYesClick = {
            hapticsViewModel.doGentleVibration()
            skipConfirmAction.value?.invoke()
        },
        handleNoClick = {
            hapticsViewModel.doGentleVibration()
            viewModel.closeCustomDialog()
            restartTimerAction.value?.invoke()
        },
        closeTimerInMillis = 5000,
        handleOnAutomaticClose = {
            viewModel.closeCustomDialog()
            restartTimerAction.value?.invoke()
        },
        onVisibilityChange = { isVisible ->
            if (isVisible) viewModel.setDimming(false)
            else viewModel.reEvaluateDimmingForCurrentState()
        }
    )
}

private data class RestPreviewFixture(
    val viewModel: AppViewModel,
    val state: WorkoutState.Rest,
)

private fun buildRestPreviewFixture(): RestPreviewFixture {
    val viewModel = AppViewModel()
    val exerciseId = UUID.fromString("30000000-0000-0000-0000-000000000001")
    val nextExerciseId = UUID.fromString("30000000-0000-0000-0000-000000000002")
    val restSet = RestSet(
        id = UUID.fromString("40000000-0000-0000-0000-000000000001"),
        timeInSeconds = 90
    )
    val nextSet = WeightSet(
        id = UUID.fromString("40000000-0000-0000-0000-000000000002"),
        reps = 8,
        weight = 80.0
    )

    val nextExercise = Exercise(
        id = nextExerciseId,
        enabled = true,
        name = "Bench Press",
        notes = "",
        sets = listOf(nextSet),
        exerciseType = ExerciseType.WEIGHT,
        minReps = 6,
        maxReps = 10,
        lowerBoundMaxHRPercent = null,
        upperBoundMaxHRPercent = null,
        equipmentId = null,
        bodyWeightPercentage = null,
        keepScreenOn = false,
        showCountDownTimer = false,
        requiresLoadCalibration = false
    )
    val currentExercise = Exercise(
        id = exerciseId,
        enabled = true,
        name = "Incline Dumbbell Press",
        notes = "",
        sets = listOf(restSet),
        exerciseType = ExerciseType.WEIGHT,
        minReps = 8,
        maxReps = 12,
        lowerBoundMaxHRPercent = null,
        upperBoundMaxHRPercent = null,
        equipmentId = null,
        bodyWeightPercentage = null,
        keepScreenOn = false,
        showCountDownTimer = false,
        requiresLoadCalibration = false
    )

    val nextState = WorkoutState.Set(
        exerciseId = nextExerciseId,
        set = nextSet,
        setIndex = 0u,
        previousSetData = WeightSetData(8, 77.5, 620.0),
        currentSetDataState = mutableStateOf(WeightSetData(8, 80.0, 640.0)),
        hasNoHistory = false,
        startTime = null,
        skipped = false,
        currentBodyWeight = 75.0,
        streak = 1,
        progressionState = ProgressionState.PROGRESS,
        isWarmupSet = false,
        equipmentId = null
    )
    val restState = WorkoutState.Rest(
        set = restSet,
        order = 1u,
        currentSetDataState = mutableStateOf(RestSetData(startTimer = 90, endTimer = 45)),
        exerciseId = exerciseId,
        nextState = nextState,
        startTime = REST_PREVIEW_FIXED_NOW.minusSeconds(45)
    )

    viewModel.exercisesById = mapOf(
        currentExercise.id to currentExercise,
        nextExercise.id to nextExercise
    )
    viewModel.supersetIdByExerciseId = emptyMap()
    viewModel.exercisesBySupersetId = emptyMap()

    val stateMachine = createPreviewWorkoutStateMachine(
        states = listOf(restState, nextState),
        timeProvider = { REST_PREVIEW_FIXED_NOW },
        startIndex = 0
    )
    setFieldValue(viewModel, "stateMachine", stateMachine)
    setCurrentWorkoutState(viewModel, restState)
    viewModel.pauseWorkout()

    return RestPreviewFixture(viewModel = viewModel, state = restState)
}

@Preview(
    name = "Rest Timer Paused [Watch4 40mm]",
    group = "RestScreen",
    device = WearPreviewDevices.GALAXY_WATCH4_40MM,
    showBackground = true,
)
@Preview(
    name = "Rest Timer Paused [Watch7 44mm]",
    group = "RestScreen",
    device = WearPreviewDevices.GALAXY_WATCH7_44MM,
    showBackground = true,
)
@Composable
private fun RestScreenPreview() {
    RestScreenPreviewContent(initialRestTimerEditMode = false)
}

@Composable
private fun RestScreenPreviewContent(initialRestTimerEditMode: Boolean) {
    val fixture = remember { buildRestPreviewFixture() }
    val context = LocalContext.current
    val navController = remember(context) { NavController(context) }
    val hapticsViewModel = remember(context) { HapticsViewModel(context, HapticsHelper(context)) }

    DisposableEffect(Unit) {
        onDispose {
            fixture.viewModel.workoutTimerService.unregisterAll()
        }
    }

    MyWorkoutAssistantTheme {
        RestScreen(
            viewModel = fixture.viewModel,
            hapticsViewModel = hapticsViewModel,
            state = fixture.state,
            hearthRateChart = { modifier ->
                HeartRateCircularChart(
                    modifier = modifier,
                    appViewModel = fixture.viewModel,
                    hapticsViewModel = hapticsViewModel,
                    hr = 128,
                    age = 30,
                    measuredMaxHeartRate = null,
                    restingHeartRate = null,
                    lowerBoundMaxHRPercent = null,
                    upperBoundMaxHRPercent = null
                )
            },
            onTimerEnd = {},
            navController = navController,
            initialRestTimerEditMode = initialRestTimerEditMode,
        )
    }
}

@Preview(
    name = "Rest Timer Edit [Watch4 40mm]",
    group = "RestScreen",
    device = WearPreviewDevices.GALAXY_WATCH4_40MM,
    showBackground = true,
)
@Preview(
    name = "Rest Timer Edit [Watch7 44mm]",
    group = "RestScreen",
    device = WearPreviewDevices.GALAXY_WATCH7_44MM,
    showBackground = true,
)
@Composable
private fun RestScreenEditPreview() {
    RestScreenPreviewContent(initialRestTimerEditMode = true)
}
