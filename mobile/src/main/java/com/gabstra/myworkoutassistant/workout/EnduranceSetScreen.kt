package com.gabstra.myworkoutassistant.workout

import android.os.SystemClock
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.Stop
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.IconButtonDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.HapticsViewModel
import com.gabstra.myworkoutassistant.composables.TimedSetExecutionLoadLabel
import com.gabstra.myworkoutassistant.shared.setdata.EnduranceSetData
import com.gabstra.myworkoutassistant.shared.sets.MIN_TIMED_DURATION_MILLIS
import com.gabstra.myworkoutassistant.shared.sets.EnduranceSet
import com.gabstra.myworkoutassistant.shared.sets.WeightedEffortSet
import com.gabstra.myworkoutassistant.shared.sets.timedDurationMillisAfterDelta
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutState
import com.gabstra.myworkoutassistant.shared.workout.timer.canResumeRunningEnduranceTimer
import com.gabstra.myworkoutassistant.shared.workout.timer.elapsedMillisForEnduranceTimer
import com.gabstra.myworkoutassistant.shared.viewmodels.WorkoutViewModel
import com.gabstra.myworkoutassistant.shared.workout.timer.WorkoutTimerService
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import java.time.Duration
import java.time.LocalDateTime


@OptIn(ExperimentalFoundationApi::class)
@Composable
fun EnduranceSetScreen (
    viewModel: WorkoutViewModel,
    hapticsViewModel: HapticsViewModel,
    modifier: Modifier,
    state: WorkoutState.Set,
    onTimerEnd: () -> Unit,
    onTimerEnabled : () -> Unit,
    onTimerDisabled: () -> Unit,
    extraInfo: (@Composable (WorkoutState.Set) -> Unit)? = null,
    exerciseTitleComposable:  @Composable () -> Unit,
    heartRateChart: @Composable () -> Unit = {},
    customComponentWrapper: @Composable (@Composable () -> Unit) -> Unit,
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()

    var hasBeenStartedOnce by remember { mutableStateOf(false) }

    var isOverLimit by remember { mutableStateOf(false) }

    val setId = state.set.id
    val autoStart = when (val set = state.set) {
        is EnduranceSet -> set.autoStart
        is WeightedEffortSet -> set.autoStart
        else -> error("EnduranceSetScreen requires an endurance or weighted effort set")
    }
    val autoStop = when (val set = state.set) {
        is EnduranceSet -> set.autoStop
        is WeightedEffortSet -> set.autoStop
        else -> error("EnduranceSetScreen requires an endurance or weighted effort set")
    }

    val exercise = remember(state.exerciseId) {
        viewModel.exercisesById[state.exerciseId]!!
    }
    val equipment = remember(state.equipmentId) { state.equipmentId?.let(viewModel::getEquipmentById) }

    var displayStartingDialog by remember(setId) { mutableStateOf(false) }
    var countdownValue by remember(setId) { mutableIntStateOf(3) }

    var showStartButton by remember(setId) {
        val recoverable = (state.currentSetData as? EnduranceSetData)
            ?.canResumeRunningEnduranceTimer(autoStop) == true
        mutableStateOf(!autoStart && state.startTime == null && !state.hasBeenExecuted && !recoverable)
    }
    var showRepeatButton by remember(setId) { mutableStateOf(state.hasBeenExecuted) }

    val previousSetStartTimer = remember(state.previousSetData) {
        (state.previousSetData as? EnduranceSetData)?.startTimer
    }
    val comparisonSetStartTimer = remember(state.historicalSetData, previousSetStartTimer) {
        (state.historicalSetData as? EnduranceSetData)?.startTimer ?: previousSetStartTimer
    }
    var currentSet by remember(setId) {
        val setData = state.currentSetData as? EnduranceSetData
        mutableStateOf(setData ?: EnduranceSetData(0, 0, false, false))
    }
    val initialStartTimer = (state.previousSetData as? EnduranceSetData)?.startTimer
        ?: currentSet.startTimer

    var isTimerInEditMode by remember { mutableStateOf(false) }


    var lastInteractionTime by remember { mutableLongStateOf(SystemClock.elapsedRealtime()) }
    val updateInteractionTime = { lastInteractionTime = SystemClock.elapsedRealtime() }

    val typography = MaterialTheme.typography
    val itemStyle = workoutValueStyle()

    LaunchedEffect(isTimerInEditMode) {
        while (isTimerInEditMode) {
            if (SystemClock.elapsedRealtime() - lastInteractionTime >= CONTROL_EDIT_INACTIVITY_TIMEOUT_MILLIS) {
                isTimerInEditMode = false
            }
            delay(1000)
        }
    }

    LaunchedEffect(currentSet.startTimer) {
        val setData = state.currentSetData as? EnduranceSetData ?: return@LaunchedEffect
        if (setData.startTimer != currentSet.startTimer) {
            state.currentSetData = setData.copy(startTimer = currentSet.startTimer)
        }
    }

    var currentMillis by remember(setId) { mutableIntStateOf(0) }
    var showStopDialog by remember { mutableStateOf(false) }

    fun markSetExecuted() {
        val setData = state.currentSetData as? EnduranceSetData ?: return
        state.currentSetData = setData.copy(hasBeenExecuted = true)
        state.hasBeenExecuted = true
    }

    fun prepareSetRepeat() {
        val setData = state.currentSetData as? EnduranceSetData ?: return
        val resetData = setData.copy(endTimer = 0, hasBeenExecuted = false)
        state.currentSetData = resetData
        state.hasBeenExecuted = false
        state.startTime = null
        currentSet = resetData
        currentMillis = 0
        isOverLimit = false
    }

    suspend fun showCountDownIfEnabled(){
        if (!exercise.showCountDownTimer) return

        countdownValue = 3
        displayStartingDialog = true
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
        }
    }

    fun onMinusClick(){
        if (currentSet.startTimer > MIN_TIMED_DURATION_MILLIS){
            currentSet = currentSet.copy(startTimer = timedDurationMillisAfterDelta(currentSet.startTimer, -TIMER_EDIT_INCREMENT_MILLIS))
            hapticsViewModel.doGentleVibration()
        }
        updateInteractionTime()
    }

    fun onPlusClick(){
        currentSet = currentSet.copy(startTimer = timedDurationMillisAfterDelta(currentSet.startTimer, TIMER_EDIT_INCREMENT_MILLIS))
        hapticsViewModel.doGentleVibration()
        updateInteractionTime()
    }

    @Composable
    fun EnduranceRunningDisplay(initialMillis: Int) {
        val setData = state.currentSetData as? EnduranceSetData
        val displayMillis = setData?.endTimer ?: initialMillis
        val overLimit = setData != null && displayMillis >= setData.startTimer && !autoStop
        if (!showStartButton && !showRepeatButton) {
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.Center) {
                LiveCaloriesLine(viewModel, displayMillis)
            }
        }
        Row(
            modifier = Modifier.fillMaxWidth().padding(horizontal = 12.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.Center
        ) {
            TimeViewer(
                modifier = Modifier.combinedClickable(
                    onClick = {},
                    onLongClick = {
                        if (showStartButton) {
                            isTimerInEditMode = !isTimerInEditMode
                            updateInteractionTime()
                            hapticsViewModel.doGentleVibration()
                        }
                    },
                    onDoubleClick = {}
                ),
                seconds = displayMillis / 1000,
                style = itemStyle,
                color = if (overLimit) MaterialTheme.colorScheme.secondary else MaterialTheme.colorScheme.onBackground,
            )
        }
    }

    val textComposable = @Composable {
        val previousTimer = comparisonSetStartTimer ?: currentSet.startTimer
        Row(
            modifier = Modifier.fillMaxWidth().padding(horizontal = 12.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.Center
        ) {
            TimeViewer(
                modifier = Modifier.combinedClickable(
                    onClick = {},
                    onLongClick = {
                        if (showStartButton) {
                            isTimerInEditMode = !isTimerInEditMode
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
                color = if (isOverLimit) MaterialTheme.colorScheme.secondary else MaterialTheme.colorScheme.onBackground,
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
    }

    val isPaused by viewModel.isPaused

    LaunchedEffect(setId, autoStart, isPaused) {
        if (state.hasBeenExecuted && !viewModel.workoutTimerService.isTimerRegistered(setId)) {
            showStartButton = false
            showRepeatButton = true
            return@LaunchedEffect
        }
        // Check if timer has already started (e.g., resuming workout)
        if (state.startTime != null) {
            showStartButton = false
            showRepeatButton = false
            // Timer has started - ensure it's registered with service
            // Don't check for completion here - let WorkoutTimerService handle it
            if (!isPaused && !viewModel.workoutTimerService.isTimerRegistered(setId)) {
                // Timer should be running - register if not already registered
                startTimer()
            }
            return@LaunchedEffect
        }

        val recovered = state.currentSetData as? EnduranceSetData
        if (recovered?.canResumeRunningEnduranceTimer(autoStop) == true) {
            val elapsedMillis = recovered.elapsedMillisForEnduranceTimer().toLong()
            state.startTime = LocalDateTime.now().minusNanos(elapsedMillis * 1_000_000L)
            showStartButton = false
            showRepeatButton = false
            if (!isPaused && !viewModel.workoutTimerService.isTimerRegistered(setId)) startTimer()
            return@LaunchedEffect
        }

        if (autoStart && !isPaused) {
            delay(500)

            showCountDownIfEnabled()

            if (state.startTime == null) {
                state.startTime = LocalDateTime.now()
            }

            hapticsViewModel.doHardVibrationTwice()
            startTimer()
        }
    }

    @Composable
    fun SetScreen(customModifier: Modifier) {
        Column (
            modifier = customModifier,
        ){
            Column(
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.spacedBy(5.dp)
            ) {
                Column(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalAlignment = Alignment.CenterHorizontally,
                    verticalArrangement = Arrangement.spacedBy(2.5.dp)
                ) {
                    Text(
                        text = stringResource(R.string.loc_timer),
                        style = MaterialTheme.typography.titleLarge,
                        textAlign = TextAlign.Center,
                    )
                    if (isTimerInEditMode) {
                        textComposable()
                    } else {
                        EnduranceRunningDisplay(initialMillis = 0)
                    }
                }
                if (showStartButton || showRepeatButton) {
                    IconButton(
                        modifier = Modifier.size(120.dp),
                        onClick = {
                            scope.launch {
                                if (showRepeatButton) {
                                    prepareSetRepeat()
                                }
                                showCountDownIfEnabled()

                                if(state.startTime == null){
                                    state.startTime = LocalDateTime.now()
                                }

                                hapticsViewModel.doHardVibrationTwice()
                                startTimer()

                                showStartButton = false
                                showRepeatButton = false
                            }
                        },
                        colors = IconButtonDefaults.iconButtonColors(containerColor = MaterialTheme.colorScheme.secondary),
                    ) {
                        Icon(
                            modifier = Modifier.size(64.dp),
                            imageVector = Icons.Default.PlayArrow,
                            contentDescription = stringResource(
                                if (showRepeatButton) R.string.loc_repeat_set_cd
                                else R.string.loc_start_cd
                            ),
                            tint = MaterialTheme.colorScheme.onBackground
                        )
                    }
                }else{
                    IconButton(
                        modifier = Modifier.size(120.dp).alpha(if(viewModel.workoutTimerService.isTimerRegistered(setId)) 1f else 0f),
                        onClick = {
                            hapticsViewModel.doGentleVibration()
                            viewModel.workoutTimerService.unregisterTimer(setId)
                            showStopDialog = true
                        },
                        colors = IconButtonDefaults.iconButtonColors(containerColor = MaterialTheme.colorScheme.error),
                    ) {
                        Icon(
                            modifier = Modifier.size(64.dp),
                            imageVector = Icons.Default.Stop,
                            contentDescription = stringResource(R.string.loc_stop_cd),
                            tint = MaterialTheme.colorScheme.onBackground
                        )
                    }
                }
            }
        }
    }

    customComponentWrapper {
        Column(
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.Center,
            modifier = modifier
        ) {
            if (isTimerInEditMode) {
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
                    onPlusTap = { onPlusClick() },
                    onPlusLongPress = { onPlusClick() },
                    isResetEnabled = currentSet.startTimer != initialStartTimer,
                    onCloseClick = { isTimerInEditMode = false },
                    onResetClick = {
                        currentSet = currentSet.copy(startTimer = initialStartTimer)
                        updateInteractionTime()
                        hapticsViewModel.doGentleVibration()
                    },
                    content = {
                        SetValueSection(
                            label = stringResource(R.string.loc_timer),
                        ) {
                            textComposable()
                        }
                    }
                )
            } else {
                WorkoutFillColumn(modifier = Modifier.fillMaxSize()) {
                    Column(
                        horizontalAlignment = Alignment.CenterHorizontally,
                        verticalArrangement = Arrangement.spacedBy(10.dp),
                    ) {
                        exerciseTitleComposable()
                        TimedSetExecutionLoadLabel(
                            equipment = equipment,
                            selectedWeight = currentSet.actualWeight,
                            editable = !autoStart && state.startTime == null && !state.hasBeenExecuted,
                            onWeightSelected = { selectedWeight ->
                                currentSet = currentSet.copy(actualWeight = selectedWeight)
                                state.currentSetData = currentSet
                            },
                        )
                        ResolvedSetNotes(state.set, exercise)
                    }
                    Column(
                        horizontalAlignment = Alignment.CenterHorizontally,
                        verticalArrangement = Arrangement.spacedBy(16.dp),
                    ) {
                        if (extraInfo != null) {
                            //HorizontalDivider(modifier = Modifier.fillMaxWidth(), thickness = 1.dp)
                            extraInfo(state)
                        }
                        SetScreen(customModifier = Modifier)
                    }
                    Column { heartRateChart() }
                }
            }
        }

        CustomDialogYesOnLongPress(
            show = showStopDialog,
            title = stringResource(R.string.loc_stop_exercise_title),
            message = stringResource(R.string.loc_stop_exercise_message),
            handleYesClick = {
                hapticsViewModel.doGentleVibration()
                onTimerDisabled()
                markSetExecuted()
                onTimerEnd()
                showStopDialog = false
            },
            handleNoClick = {
                hapticsViewModel.doGentleVibration()
                showStopDialog = false
                startTimer()
            },
            handleOnAutomaticClose = {},
            holdTimeInMillis = 1000,
            onVisibilityChange = { isVisible ->
                if (isVisible) {
                    viewModel.setDimming(false)
                } else {
                    viewModel.reEvaluateDimmingForCurrentState()
                }
            }
        )

        CountdownOverlayBox(displayStartingDialog, countdownValue)
    }
}

