package com.gabstra.myworkoutassistant.composables

import android.os.SystemClock
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.Replay
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.wear.compose.material3.Icon
import androidx.wear.compose.material3.MaterialTheme
import com.gabstra.myworkoutassistant.presentation.theme.numeralMicro
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.data.AppViewModel
import com.gabstra.myworkoutassistant.data.HapticsViewModel
import com.gabstra.myworkoutassistant.shared.Green
import com.gabstra.myworkoutassistant.shared.buildTimedSetGoalLabel
import com.gabstra.myworkoutassistant.shared.setdata.EnduranceSetData
import com.gabstra.myworkoutassistant.shared.sets.EnduranceSet
import com.gabstra.myworkoutassistant.presentation.theme.tertiaryContent
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutState
import com.gabstra.myworkoutassistant.shared.workout.timer.canResumeRunningEnduranceTimer
import com.gabstra.myworkoutassistant.shared.workout.timer.elapsedMillisForEnduranceTimer
import com.gabstra.myworkoutassistant.shared.workout.timer.WorkoutTimerService
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import java.time.LocalDateTime


@OptIn(ExperimentalFoundationApi::class)
@Composable
fun EnduranceSetScreen (
    viewModel: AppViewModel,
    hapticsViewModel: HapticsViewModel,
    modifier: Modifier,
    state: WorkoutState.Set,
    onTimerEnd: () -> Unit,
    onTimerEnabled : () -> Unit,
    onTimerDisabled: () -> Unit,
    extraInfo: (@Composable (WorkoutState.Set) -> Unit)? = null,
    exerciseTitleComposable:  @Composable () -> Unit,
    customComponentWrapper: @Composable (@Composable () -> Unit) -> Unit,
) {
    val context = LocalContext.current
    val enduranceScreenDescription = stringResource(R.string.components_semantics_endurance_set_screen)
    val scope = rememberWearCoroutineScope()
    val equipment = remember(state.equipmentId) { state.equipmentId?.let(viewModel::getEquipmentById) }
    var autoStartJob by remember(state.set.id) { mutableStateOf<Job?>(null) }
    val topOverlayController = LocalTopOverlayController.current

    DisposableEffect(state.set.id) {
        onDispose {
            // Clean up auto-start job when composable is disposed
            // Timer service continues running in background and will unregister when timer completes
            autoStartJob?.cancel()
            viewModel.closeSetStopControlsDialog()
            topOverlayController.clear("endurance_countdown_${state.set.id}")
        }
    }

    var hasBeenStartedOnce by remember { mutableStateOf(false) }

    var isOverLimit by remember { mutableStateOf(false) }

    val set = state.set as EnduranceSet

    fun hasRecoverableEnduranceProgress(setData: EnduranceSetData?): Boolean {
        return setData?.canResumeRunningEnduranceTimer(set.autoStop) == true
    }

    val exercise = remember(state.exerciseId) {
        viewModel.exercisesById[state.exerciseId]!!
    }

    var displayStartingDialog by remember(set.id) { mutableStateOf(false) }
    var countdownValue by remember(set.id) { mutableIntStateOf(3) }
    var countdownInitiated by remember(set.id) { mutableStateOf(false) }

    val restoredEnduranceData = state.currentSetData as? EnduranceSetData
    val hasRecoveredProgress = hasRecoverableEnduranceProgress(restoredEnduranceData)
    var showStartButton by remember(set.id) {
        mutableStateOf(!set.autoStart && state.startTime == null && !hasRecoveredProgress)
    }
    var showRepeatButton by remember(set.id) { mutableStateOf(false) }

    fun markSetExecuted() {
        val setData = state.currentSetData as? EnduranceSetData ?: return
        state.currentSetData = setData.copy(hasBeenExecuted = true)
        state.hasBeenExecuted = true
    }

    fun clearExecutedFlag() {
        val setData = state.currentSetData as? EnduranceSetData ?: return
        state.currentSetData = setData.copy(hasBeenExecuted = false)
        state.hasBeenExecuted = false
    }

    val previousSetStartTimer = remember(state.previousSetData) {
        (state.previousSetData as? EnduranceSetData)?.startTimer
    }
    val historicalSetStartTimer = remember(state.historicalSetData) {
        (state.historicalSetData as? EnduranceSetData)?.startTimer
    }
    val timerUiState by viewModel.workoutTimerService.timerUiState(set.id).collectAsState(initial = null)
    var currentSet by remember(set.id) {
        val setData = state.currentSetData as? EnduranceSetData
        mutableStateOf(setData ?: EnduranceSetData(0, 0, false, false))
    }
    val initialActualWeight = remember(set.id) { currentSet.actualWeight }
    val availableWeights = remember(equipment) { viewModel.getWeightByEquipment(equipment).sorted() }
    var isWeightInEditMode by remember(set.id) { mutableStateOf(false) }

    fun changeWeight(offset: Int) {
        val currentWeight = currentSet.actualWeight ?: return
        if (availableWeights.isEmpty()) return
        val currentIndex = availableWeights.indices.minByOrNull {
            kotlin.math.abs(availableWeights[it] - currentWeight)
        } ?: return
        val nextIndex = (currentIndex + offset).coerceIn(availableWeights.indices)
        currentSet = currentSet.copy(actualWeight = availableWeights[nextIndex])
        state.currentSetData = currentSet
        hapticsViewModel.doGentleVibration()
    }
    val initialStartTimer = (state.previousSetData as? EnduranceSetData)?.startTimer
        ?: currentSet.startTimer
    var lastLiveDisplayMillis by remember(set.id) { mutableIntStateOf(0) }

    var isTimerInEditMode by remember { mutableStateOf(false) }
    var wasTimerRunningBeforeEditMode by remember(set.id) { mutableStateOf(false) }
    var pausedElapsedMillisForEditMode by remember(set.id) { mutableIntStateOf(-1) }


    var lastInteractionTime by remember { mutableLongStateOf(SystemClock.elapsedRealtime()) }
    val updateInteractionTime = { lastInteractionTime = SystemClock.elapsedRealtime() }
    val isPaused by viewModel.isPaused
    val showSetStopControlsDialog by viewModel.isSetStopControlsDialogOpen.collectAsState()

    val typography = MaterialTheme.typography
    val headerStyle = MaterialTheme.typography.bodyExtraSmall
    val itemStyle = remember(typography) {
        typography.numeralSmall
    }

    fun pauseRunningTimerForEditMode() {
        val setData = state.currentSetData as? EnduranceSetData ?: return
        if (!viewModel.workoutTimerService.isTimerRegistered(set.id)) {
            wasTimerRunningBeforeEditMode = false
            pausedElapsedMillisForEditMode = -1
            return
        }

        val elapsedMillis = setData.elapsedMillisForEnduranceTimer()
        wasTimerRunningBeforeEditMode = true
        pausedElapsedMillisForEditMode = elapsedMillis
        state.currentSetData = setData.copy(endTimer = elapsedMillis)

        if (wasTimerRunningBeforeEditMode) {
            viewModel.workoutTimerService.unregisterTimer(set.id)
        }
    }

    fun resumeTimerAfterEditMode() {
        if (!wasTimerRunningBeforeEditMode) return

        val setData = state.currentSetData as? EnduranceSetData ?: return
        val elapsedMillis = pausedElapsedMillisForEditMode.coerceAtLeast(0)

        state.startTime = LocalDateTime.now().minusNanos(elapsedMillis.toLong() * 1_000_000L)
        state.currentSetData = setData.copy(endTimer = elapsedMillis)

        if (!isPaused && !viewModel.workoutTimerService.isTimerRegistered(set.id)) {
            viewModel.workoutTimerService.registerTimer(
                state = state,
                callbacks = WorkoutTimerService.TimerCallbacks(
                    onTimerEnd = {
                        markSetExecuted()
                        hapticsViewModel.doHardVibrationTwiceWithBeep()
                        onTimerEnd()
                    },
                    onTimerEnabled = onTimerEnabled,
                    onTimerDisabled = onTimerDisabled
                )
            )
        }

        wasTimerRunningBeforeEditMode = false
        pausedElapsedMillisForEditMode = -1
    }

    fun setTimerEditMode(enabled: Boolean) {
        if (isTimerInEditMode == enabled) return
        if (enabled) {
            pauseRunningTimerForEditMode()
            updateInteractionTime()
        } else {
            resumeTimerAfterEditMode()
        }
        isTimerInEditMode = enabled
    }

    LaunchedEffect(isTimerInEditMode) {
        while (isTimerInEditMode) {
            if (System.currentTimeMillis() - lastInteractionTime > WEAR_CONTROL_EDIT_INACTIVITY_TIMEOUT_MILLIS) {
                setTimerEditMode(false)
            }
            delay(1000) // Check every second
        }
    }

    LaunchedEffect(currentSet.startTimer) {
        val setData = state.currentSetData as? EnduranceSetData ?: return@LaunchedEffect
        if (setData.startTimer != currentSet.startTimer) {
            state.currentSetData = setData.copy(startTimer = currentSet.startTimer)
        }
    }

    LaunchedEffect(timerUiState?.displayMillis) {
        timerUiState?.displayMillis?.let { displayMillis ->
            lastLiveDisplayMillis = displayMillis.coerceAtLeast(0)
        }
    }

    var currentMillis by remember(set.id) { mutableIntStateOf(0) }
    fun requestStop() {
        hapticsViewModel.doGentleVibration()
        viewModel.workoutTimerService.unregisterTimer(set.id)
        markSetExecuted()
        onTimerDisabled()
        onTimerEnd()
    }


    suspend fun showCountDownIfEnabled(){
        if(!exercise.showCountDownTimer) return
        // Prevent multiple simultaneous countdowns
        if (displayStartingDialog || countdownInitiated) return

        // Set guard flags first to prevent race conditions
        countdownInitiated = true
        displayStartingDialog = true
        // Ensure countdownValue is set to 3 after dialog is shown to prevent brief flash
        countdownValue = 3
        try {
            delay(500)
            hapticsViewModel.doHardVibration()
            delay(1000)
            countdownValue = 2
            hapticsViewModel.doHardVibration()
            delay(1000)
            countdownValue = 1
            hapticsViewModel.doHardVibration()
            delay(1000)
            hapticsViewModel.doHardVibrationTwice()
        } finally {
            displayStartingDialog = false
            countdownInitiated = false
        }
    }

    LaunchedEffect(displayStartingDialog) {
        if (displayStartingDialog) {
            viewModel.setDimming(false)
        } else {
            viewModel.reEvaluateDimmingForCurrentState()
        }
    }

    LaunchedEffect(displayStartingDialog, countdownValue, state.set.id) {
        val owner = "endurance_countdown_${state.set.id}"
        if (displayStartingDialog) {
            topOverlayController.show(owner = owner) {
                CountdownOverlayBox(
                    show = true,
                    time = countdownValue
                )
            }
        } else {
            topOverlayController.clear(owner)
        }
    }

    fun changeTimerBy(deltaMillis: Int) {
        val newTimerValue = timedDurationMillisAfterDelta(currentSet.startTimer, deltaMillis)
        if (newTimerValue == currentSet.startTimer) {
            updateInteractionTime()
            return
        }
        currentSet = currentSet.copy(startTimer = newTimerValue)
        hapticsViewModel.doGentleVibration()
        updateInteractionTime()
    }

    fun onMinusClick() = changeTimerBy(-5000)

    fun onPlusClick() = changeTimerBy(5000)

    fun resolveEnduranceDisplayMillis(): Int {
        val targetMillis = currentSet.startTimer.coerceAtLeast(0)
        return when {
            timerUiState != null -> timerUiState!!.displayMillis.coerceAtLeast(0)
            state.hasBeenExecuted && set.autoStop -> targetMillis
            state.startTime == null -> 0
            else -> lastLiveDisplayMillis.coerceAtLeast(0)
        }
    }

    @Composable
    fun EnduranceRunningDisplay(initialMillis: Int) {
        val displayMillis = resolveEnduranceDisplayMillis()
        val overLimit = displayMillis >= currentSet.startTimer && !set.autoStop
        val showCalories by viewModel.calorieDisplayEnabled
        val latestHeartRate by viewModel.latestHeartRateBpm
        val liveCaloriesKcal by viewModel.liveCaloriesKcal
        val liveCaloriesPerMinute by viewModel.liveCaloriesPerMinute

        // Feed the per-set calorie integral on every clock tick and HR update;
        // the accumulator charges each interval at the previous sample's rate.
        LaunchedEffect(displayMillis, latestHeartRate) {
            if (showCalories) {
                viewModel.feedLiveCalorieSample(latestHeartRate, displayMillis.toLong())
            }
        }
        Column(
            modifier = Modifier.fillMaxWidth(),
            verticalArrangement = Arrangement.spacedBy(7.5.dp),
            horizontalAlignment = Alignment.CenterHorizontally
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.Center
            ) {
                TimeViewer(
                    modifier = Modifier.combinedClickable(
                        onClick = {},
                        onLongClick = {
                            if (showStartButton) {
                                setTimerEditMode(!isTimerInEditMode)
                                updateInteractionTime()
                                hapticsViewModel.doGentleVibration()
                            }
                        },
                        onDoubleClick = {}
                    ),
                    seconds = displayMillis / 1000,
                    style = itemStyle,
                    color = if (overLimit) Green else MaterialTheme.colorScheme.onBackground,
                )
            }
            if (showCalories && liveCaloriesKcal > 0) {
                SetValueSection(
                    label = stringResource(R.string.set_label_calories),
                    headerStyle = MaterialTheme.typography.bodyExtraSmall,
                ) {
                    TightNumericText(
                        text = styledMetricSuffixes(
                            stringResource(R.string.set_calories_value, liveCaloriesKcal, liveCaloriesPerMinute),
                            MaterialTheme.colorScheme.tertiaryContent, "kcal", "/min",
                        ),
                        style = MaterialTheme.typography.numeralMicro,
                        textAlign = TextAlign.Center,
                        color = MaterialTheme.colorScheme.onBackground
                    )
                }
            }
        }
    }

    val textComposable = @Composable {
        val previousTimer = previousSetStartTimer ?: currentSet.startTimer
        val comparisonTimer = historicalSetStartTimer ?: previousTimer
        val isDifferent = currentSet.startTimer != comparisonTimer
        Row(
            modifier = Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.Center
        ) {
            TimeViewer(
                modifier = Modifier.combinedClickable(
                    onClick = {},
                    onLongClick = {
                        if (showStartButton) {
                            setTimerEditMode(!isTimerInEditMode)
                            updateInteractionTime()
                            hapticsViewModel.doGentleVibration()
                        }
                    },
                    onDoubleClick = {
                        if (isTimerInEditMode) {
                            currentSet = currentSet.copy(startTimer = previousTimer)
                            hapticsViewModel.doHardVibrationTwice()
                        }
                    }
                ),
                seconds = (if (isTimerInEditMode) currentSet.startTimer else currentMillis) / 1000,
                style = itemStyle,
                color = if (isOverLimit) Green else if (isDifferent) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onBackground,
            )
        }
    }

    fun startTimer() {
        viewModel.resetLiveCalorieAccumulator()
        // Ensure startTime is set
        if (state.startTime == null) {
            state.startTime = LocalDateTime.now()
        }
        
        // Register timer with service - it will handle updates
        viewModel.workoutTimerService.registerTimer(
            state = state,
            callbacks = WorkoutTimerService.TimerCallbacks(
                onTimerEnd = {
                    markSetExecuted()
                    hapticsViewModel.doHardVibrationTwiceWithBeep()
                    onTimerEnd()
                },
                onTimerEnabled = onTimerEnabled,
                onTimerDisabled = onTimerDisabled
            )
        )

        if (!hasBeenStartedOnce) hasBeenStartedOnce = true
        showRepeatButton = false
    }

    LaunchedEffect(set.id, set.autoStart, isPaused) {
        val setData = state.currentSetData as? EnduranceSetData
        state.hasBeenExecuted = setData?.hasBeenExecuted == true

        // Check if timer has already started (e.g., resuming workout)
        // Note: state.startTime check is inside the effect, not a dependency, to prevent
        // double-triggering when state.startTime changes from null to a value
        if (state.startTime != null) {
            val isRegistered = viewModel.workoutTimerService.isTimerRegistered(set.id)
            if (!isRegistered && state.hasBeenExecuted) {
                // Set has already been executed and user navigated back to it.
                // Do not auto-start here; show explicit repeat action.
                showStartButton = false
                showRepeatButton = true
                autoStartJob?.cancel()
                return@LaunchedEffect
            }
            if (!isPaused && !isRegistered && !state.hasBeenExecuted) {
                startTimer()
            }
            showStartButton = false
            showRepeatButton = false
            autoStartJob?.cancel()
            return@LaunchedEffect
        }

        val recoveredSetData = state.currentSetData as? EnduranceSetData
        val hasRecoverableProgress = hasRecoverableEnduranceProgress(recoveredSetData)
        if (hasRecoverableProgress) {
            val elapsedMillis = recoveredSetData?.elapsedMillisForEnduranceTimer()
                ?: return@LaunchedEffect
            state.startTime = LocalDateTime.now()
                .minusNanos(elapsedMillis.toLong() * 1_000_000L)
            showStartButton = false
            showRepeatButton = false
            if (!isPaused && !viewModel.workoutTimerService.isTimerRegistered(set.id)) {
                startTimer()
            }
            autoStartJob?.cancel()
            return@LaunchedEffect
        }

        if (!set.autoStart) {
            autoStartJob?.cancel()
            return@LaunchedEffect
        }

        if (isPaused) {
            autoStartJob?.cancel()
            return@LaunchedEffect
        }

        if (autoStartJob?.isActive != true) {
            autoStartJob = scope.launch {
                delay(500)
                showCountDownIfEnabled()

                if (state.startTime == null) {
                    state.startTime = LocalDateTime.now()
                }

                hapticsViewModel.doHardVibrationTwice()
                startTimer()
            }
        }
    }

    @Composable
    fun SetScreen(customModifier: Modifier) {
        Column(
            modifier = customModifier,
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(2.5.dp, alignment = Alignment.Top)
        ) {
            SetValueSection(label = stringResource(R.string.set_label_timer), headerStyle = headerStyle) {
                if (isTimerInEditMode) {
                    textComposable()
                } else {
                    EnduranceRunningDisplay(initialMillis = 0)
                }
            }

            val timedSetGoalLabel = buildTimedSetGoalLabel(state.set)
            if (timedSetGoalLabel != null) {
                SetValueSection(label = stringResource(R.string.set_label_goal), headerStyle = headerStyle) {
                    SeparatedText(
                        text = timedSetGoalLabel,
                        style = itemStyle,
                    )
                }
            }

            if (showStartButton) {
                EnhancedIconButton(
                    modifier = Modifier.size(WearStandardIconButtonSize),
                    hitBoxScale = 1f,
                    onClick = {
                        autoStartJob?.cancel()
                        scope.launch {
                            showCountDownIfEnabled()

                            if (state.startTime == null) {
                                state.startTime = LocalDateTime.now()
                            }

                            hapticsViewModel.doHardVibrationTwice()
                            startTimer()

                            showStartButton = false
                            showRepeatButton = false
                            autoStartJob?.cancel()
                        }
                    },
                    colors = wearColoredIconButtonColors(containerColor = Green),
                ) {
                    Icon(
                        modifier = Modifier.size(WearStandardIconButtonIconSize),
                        imageVector = Icons.Default.PlayArrow,
                        contentDescription = stringResource(R.string.set_cd_start),
                        tint = androidx.wear.compose.material3.LocalContentColor.current
                    )
                }
            }

            if (showRepeatButton) {
                val repeatSetDescription = stringResource(R.string.set_cd_repeat_set)
                EnhancedIconButton(
                    modifier = Modifier
                        .size(WearStandardIconButtonSize)
                        .semantics { contentDescription = repeatSetDescription },
                    hitBoxScale = 1f,
                    colors = wearColoredIconButtonColors(containerColor = MaterialTheme.colorScheme.primary),
                    onClick = {
                        autoStartJob?.cancel()
                        viewModel.workoutTimerService.unregisterTimer(set.id)
                        val setData = state.currentSetData as? EnduranceSetData
                        if (setData != null) {
                            val resetStartTimer = currentSet.startTimer.coerceAtLeast(0)
                            state.currentSetData = setData.copy(
                                startTimer = resetStartTimer,
                                endTimer = 0,
                                hasBeenExecuted = false
                            )
                            currentSet = state.currentSetData as EnduranceSetData
                            currentMillis = 0
                            isOverLimit = false
                            state.startTime = null
                            clearExecutedFlag()
                            showStartButton = false
                            showRepeatButton = false

                            scope.launch {
                                showCountDownIfEnabled()
                                state.startTime = LocalDateTime.now()
                                hapticsViewModel.doHardVibrationTwice()
                                startTimer()
                            }
                        }
                    }
                ) {
                    Icon(
                        modifier = Modifier.size(WearStandardIconButtonIconSize),
                        imageVector = Icons.Default.Replay,
                        contentDescription = stringResource(R.string.set_cd_repeat_set),
                        tint = androidx.wear.compose.material3.LocalContentColor.current
                    )
                }
            }

        }
    }

    customComponentWrapper {
        Box(
            modifier = modifier
                .fillMaxSize()
                .semantics {
                contentDescription = enduranceScreenDescription
            }
        ) {
            if (isWeightInEditMode) {
                val currentWeight = currentSet.actualWeight
                val currentIndex = currentWeight?.let { weight ->
                    availableWeights.indices.minByOrNull { kotlin.math.abs(availableWeights[it] - weight) }
                }
                ControlButtonsVertical(
                    modifier = Modifier.fillMaxSize(),
                    onMinusTap = { changeWeight(-1) },
                    onMinusLongPress = { changeWeight(-1) },
                    onMinusCoarse = { changeWeight(-4) },
                    onPlusTap = { changeWeight(1) },
                    onPlusLongPress = { changeWeight(1) },
                    onPlusCoarse = { changeWeight(4) },
                    isMinusEnabled = currentIndex?.let { it > 0 } == true,
                    isPlusEnabled = currentIndex?.let { it < availableWeights.lastIndex } == true,
                    isResetEnabled = currentSet.actualWeight != initialActualWeight,
                    onCloseClick = { isWeightInEditMode = false },
                    onResetClick = {
                        currentSet = currentSet.copy(actualWeight = initialActualWeight)
                        state.currentSetData = currentSet
                    },
                    content = {
                        SetValueSection(label = stringResource(R.string.set_label_load), headerStyle = headerStyle) {
                            TightNumericText(
                                text = currentSet.actualWeight?.let {
                                    equipment?.formatWeight(it)
                                        ?: stringResource(R.string.components_weight_kg, it)
                                } ?: "-",
                                style = itemStyle,
                            )
                        }
                    },
                )
            } else if (isTimerInEditMode) {
                ControlButtonsVertical(
                    modifier = Modifier
                        .fillMaxSize()
                        .clickable(
                            interactionSource = null,
                            indication = null
                        ) {
                            updateInteractionTime()
                        },
                    onMinusTap = { onMinusClick() },
                    onMinusLongPress = { onMinusClick() },
                    onMinusCoarse = { changeTimerBy(-15000) },
                    onPlusTap = { onPlusClick() },
                    onPlusLongPress = { onPlusClick() },
                    onPlusCoarse = { changeTimerBy(15000) },
                    isResetEnabled = currentSet.startTimer != initialStartTimer,
                    onCloseClick = {
                        setTimerEditMode(false)
                    },
                    onResetClick = {
                        currentSet = currentSet.copy(startTimer = initialStartTimer)
                        updateInteractionTime()
                        hapticsViewModel.doGentleVibration()
                    },
                    content = {
                        SetValueSection(label = stringResource(R.string.set_label_timer), headerStyle = headerStyle) {
                            textComposable()
                        }
                    }
                )
            } else {
                Column(
                    modifier = Modifier
                        .fillMaxSize()
                        .verticalScroll(rememberScrollState()),
                    horizontalAlignment = Alignment.CenterHorizontally
                ) {
                    Column(
                        verticalArrangement = Arrangement.spacedBy(5.dp)
                    ) {
                        exerciseTitleComposable()
                        currentSet.actualWeight?.let { weight ->
                            LabeledNumericValue(
                                label = stringResource(R.string.set_load_label),
                                value = equipment?.formatWeight(weight)
                                    ?: stringResource(R.string.components_weight_kg, weight),
                                style = MaterialTheme.typography.labelMedium,
                                modifier = Modifier.combinedClickable(
                                    onClick = {},
                                    onLongClick = {
                                        if (!set.autoStart && state.startTime == null && !state.hasBeenExecuted && availableWeights.isNotEmpty()) {
                                            isWeightInEditMode = true
                                            hapticsViewModel.doGentleVibration()
                                        }
                                    },
                                ),
                            )
                        }
                        if (extraInfo != null) {
                            //HorizontalDivider(modifier = Modifier.fillMaxWidth(), thickness = 1.dp)
                            extraInfo(state)
                        }
                    }
                    Spacer(modifier = Modifier.height(5.dp))
                    SetScreen(customModifier = Modifier.fillMaxWidth())
                }
            }
        }

        if (showSetStopControlsDialog && viewModel.workoutTimerService.isTimerRegistered(set.id)) {
            SetStopControlsDialog(
                isSingleSetExercise = viewModel.getAllExerciseWorkoutStates(state.exerciseId).size == 1,
                onStop = {
                    viewModel.closeSetStopControlsDialog()
                    requestStop()
                },
                onDismiss = viewModel::closeSetStopControlsDialog,
            )
        }

    }
}
