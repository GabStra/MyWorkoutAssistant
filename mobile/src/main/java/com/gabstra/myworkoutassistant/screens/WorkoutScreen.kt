package com.gabstra.myworkoutassistant.screens

import androidx.compose.runtime.key
import androidx.compose.runtime.produceState
import com.gabstra.myworkoutassistant.shared.cycling.hasPowerIndicator
import com.gabstra.myworkoutassistant.shared.cycling.resolvedPowerTarget
import com.gabstra.myworkoutassistant.composables.SensorsConnectedScreen
import com.gabstra.myworkoutassistant.composables.SENSORS_CONNECTED_DISPLAY_MS
import com.gabstra.myworkoutassistant.composables.ConnectedSensor
import com.gabstra.myworkoutassistant.shared.cycling.BleCyclingPowerSource
import com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerDisplayMode
import com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerPreferences
import com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerStatus
import com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerTargetStatus
import com.gabstra.myworkoutassistant.workout.CyclingPowerPage
import com.gabstra.myworkoutassistant.workout.WorkoutProgressBar
import com.gabstra.myworkoutassistant.composables.SeparatedText
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.combinedClickable

import android.content.Context
import android.content.SharedPreferences
import android.Manifest
import android.content.pm.PackageManager
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.EnterTransition
import androidx.compose.animation.ExitTransition
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.basicMarquee
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.size
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.AccessTimeFilled
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import com.gabstra.myworkoutassistant.composables.StandardDialog
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.platform.LocalResources
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import androidx.core.content.edit
import androidx.core.content.ContextCompat
import com.gabstra.myworkoutassistant.R
import androidx.lifecycle.viewmodel.compose.viewModel
import com.gabstra.myworkoutassistant.AppViewModel
import com.gabstra.myworkoutassistant.HapticsViewModel
import com.gabstra.myworkoutassistant.ScreenData
import com.gabstra.myworkoutassistant.composables.AppCircularLoadingIndicator
import com.gabstra.myworkoutassistant.heart_rate.ExternalHeartRateController
import com.gabstra.myworkoutassistant.heart_rate.ExternalHeartRateConnectionState
import com.gabstra.myworkoutassistant.heart_rate.PolarHeartRateViewModel
import com.gabstra.myworkoutassistant.heart_rate.WhoopHeartRateViewModel
import com.gabstra.myworkoutassistant.heart_rate.hasBluetoothPermission
import com.gabstra.myworkoutassistant.notifications.cancelActiveWorkoutNotification
import com.gabstra.myworkoutassistant.notifications.isAppInForeground
import com.gabstra.myworkoutassistant.notifications.showActiveWorkoutNotification
import com.gabstra.myworkoutassistant.notifications.showTimerCompletedNotification
import com.gabstra.myworkoutassistant.running.PhoneRunTracker
import com.gabstra.myworkoutassistant.shared.HeartRateSource
import com.gabstra.myworkoutassistant.shared.workout.completion.CompletionPushState
import com.gabstra.myworkoutassistant.shared.workout.completion.matchesSession
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutState
import com.gabstra.myworkoutassistant.shared.setdata.RestSetData
import com.gabstra.myworkoutassistant.shared.setdata.EnduranceSetData
import com.gabstra.myworkoutassistant.shared.setdata.TimedDurationSetData
import com.gabstra.myworkoutassistant.shared.viewmodels.WorkoutViewModel
import com.gabstra.myworkoutassistant.shared.workoutcomponents.SupersetCadenceMode
import com.gabstra.myworkoutassistant.workout.CustomDialogYesOnLongPress
import com.gabstra.myworkoutassistant.workout.CalibrationLoadScreen
import com.gabstra.myworkoutassistant.workout.CalibrationPager
import com.gabstra.myworkoutassistant.workout.LocalDiscardWorkout
import com.gabstra.myworkoutassistant.workout.AutoRegulationRIRScreen
import com.gabstra.myworkoutassistant.workout.CalibrationRIRScreen
import com.gabstra.myworkoutassistant.workout.ExerciseScreen
import com.gabstra.myworkoutassistant.workout.KeepOn
import com.gabstra.myworkoutassistant.workout.HeartRateLinearChart
import com.gabstra.myworkoutassistant.workout.WorkoutDisplayPreferences
import com.gabstra.myworkoutassistant.workout.LifecycleObserver
import com.gabstra.myworkoutassistant.workout.LoadingText
import com.gabstra.myworkoutassistant.workout.RestScreen
import com.gabstra.myworkoutassistant.workout.TimeViewer
import com.gabstra.myworkoutassistant.workout.WorkoutCompleteScreen
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

@Composable
private fun MobileRestTimerHeader(
    state: WorkoutState.Rest,
    viewModel: WorkoutViewModel,
    modifier: Modifier = Modifier,
) {
    val timerUiState by viewModel.workoutTimerService
        .timerUiState(state.set.id)
        .collectAsState(initial = null)
    val restSetData = state.currentSetData as? RestSetData
    val seconds = timerUiState?.displaySeconds ?: restSetData?.endTimer ?: 0

    Row(
        modifier = modifier,
        horizontalArrangement = Arrangement.Center,
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(
            modifier = Modifier.size(20.dp),
            imageVector = Icons.Filled.AccessTimeFilled,
            contentDescription = stringResource(R.string.workout_rest_timer_cd),
            tint = MaterialTheme.colorScheme.onBackground,
        )
        androidx.compose.foundation.layout.Spacer(modifier = Modifier.size(8.dp))
        TimeViewer(
            seconds = seconds.coerceAtLeast(0),
            style = MaterialTheme.typography.titleLarge.copy(fontWeight = FontWeight.SemiBold),
            color = MaterialTheme.colorScheme.onBackground,
        )
    }
}

@Composable
private fun MobileSetTimerHeader(
    state: WorkoutState.Set,
    viewModel: WorkoutViewModel,
    modifier: Modifier = Modifier,
) {
    val timerUiState by viewModel.workoutTimerService
        .timerUiState(state.set.id)
        .collectAsState(initial = null)
    val fallbackSeconds = when (val setData = state.currentSetData) {
        is TimedDurationSetData -> setData.endTimer / 1000
        is EnduranceSetData -> setData.endTimer / 1000
        else -> 0
    }
    val seconds = timerUiState?.displaySeconds ?: fallbackSeconds

    Row(
        modifier = modifier,
        horizontalArrangement = Arrangement.Center,
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(
            modifier = Modifier.size(20.dp),
            imageVector = Icons.Filled.AccessTimeFilled,
            contentDescription = stringResource(R.string.workout_set_timer_cd),
            tint = MaterialTheme.colorScheme.onBackground,
        )
        androidx.compose.foundation.layout.Spacer(modifier = Modifier.size(8.dp))
        TimeViewer(
            seconds = seconds.coerceAtLeast(0),
            style = MaterialTheme.typography.titleLarge.copy(fontWeight = FontWeight.SemiBold),
            color = MaterialTheme.colorScheme.onBackground,
        )
    }
}

@Composable
private fun MobileSupersetTimerHeader(
    timer: WorkoutViewModel.SupersetTimerInfo,
    viewModel: WorkoutViewModel,
    modifier: Modifier = Modifier,
) {
    val timerUiState by viewModel.workoutTimerService
        .timerUiState(timer.supersetId)
        .collectAsState(initial = null)

    Row(
        modifier = modifier,
        horizontalArrangement = Arrangement.Center,
        verticalAlignment = Alignment.CenterVertically,
    ) {
        if (timer.isCadence) {
            Text(
                text = stringResource(
                    if (timer.cadenceMode == SupersetCadenceMode.MEMBER) R.string.workout_header_emom
                    else R.string.workout_header_round,
                ),
                style = MaterialTheme.typography.labelLarge,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            androidx.compose.foundation.layout.Spacer(modifier = Modifier.size(8.dp))
        }
        Icon(
            modifier = Modifier.size(20.dp),
            imageVector = Icons.Filled.AccessTimeFilled,
            contentDescription = stringResource(R.string.workout_superset_timer_cd),
            tint = MaterialTheme.colorScheme.onBackground,
        )
        androidx.compose.foundation.layout.Spacer(modifier = Modifier.size(8.dp))
        TimeViewer(
            seconds = (timerUiState?.displaySeconds ?: 0).coerceAtLeast(0),
            style = MaterialTheme.typography.titleLarge.copy(fontWeight = FontWeight.SemiBold),
            color = MaterialTheme.colorScheme.onBackground,
        )
    }
}

/** The controls page works on a Set, so calibration steps describe the set they belong to. */
private fun calibrationControlsSet(
    exerciseId: java.util.UUID,
    set: com.gabstra.myworkoutassistant.shared.sets.Set,
    setIndex: UInt,
    currentSetDataState: androidx.compose.runtime.MutableState<com.gabstra.myworkoutassistant.shared.setdata.SetData>,
    equipmentId: java.util.UUID?,
    currentBodyWeight: Double,
    isAutoRegulation: Boolean = false,
) = WorkoutState.Set(
    exerciseId = exerciseId,
    set = set,
    setIndex = setIndex,
    previousSetData = null,
    currentSetDataState = currentSetDataState,
    hasNoHistory = true,
    startTime = null,
    skipped = false,
    currentBodyWeight = currentBodyWeight,
    plateChangeResult = null,
    streak = 0,
    progressionState = null,
    isWarmupSet = false,
    equipmentId = equipmentId,
    isCalibrationSet = !isAutoRegulation,
    isAutoRegulationWorkSet = isAutoRegulation,
)

/** What the generic back/close affordances may do for the current workout state. */
internal enum class WorkoutLeaveDecision {
    /** Ask the user to confirm leaving an active session. */
    CONFIRM_LEAVE,

    /** The completion is durably saved for this session; leaving is safe. */
    EXIT_AFTER_COMPLETION,

    /** Completion is still running or failed; leaving would lose the save/retry path. */
    BLOCK_UNTIL_COMPLETION_SAVED,
}

/**
 * The generic back/close path is not the completion screen's own Done action. It may only
 * leave a completed session once the completion push for *this* session has succeeded;
 * while it is running or failed, back/close must not navigate away.
 */
internal fun resolveWorkoutLeaveDecision(
    workoutState: WorkoutState,
    completionPushState: CompletionPushState,
): WorkoutLeaveDecision {
    if (workoutState !is WorkoutState.Completed) {
        return WorkoutLeaveDecision.CONFIRM_LEAVE
    }
    val completionForSession = completionPushState.takeIf {
        it.matchesSession(workoutState.startWorkoutTime)
    }
    return if (completionForSession is CompletionPushState.Succeeded) {
        WorkoutLeaveDecision.EXIT_AFTER_COMPLETION
    } else {
        WorkoutLeaveDecision.BLOCK_UNTIL_COMPLETION_SAVED
    }
}

/**
 * Clears the process-wide "workout in progress" state when the user leaves a workout.
 *
 * Both the generic back/close exit after a saved completion and the leave-confirmation path
 * must run this: the flag gates profile switching, and the notification must not outlive the
 * session. The completion signal is only cleared by [clearCompletedWorkoutExitState], since an
 * abandoned in-progress session has no completion to signal.
 */
internal fun clearWorkoutInProgressState(
    preferences: SharedPreferences,
    cancelNotification: () -> Unit,
) {
    preferences.edit { putBoolean("isWorkoutInProgress", false) }
    cancelNotification()
}

/**
 * Cleanup for the direct back/close exit of a completed session. Mirrors the completion
 * screen's Done action so leaving before its delayed `LaunchedEffect` runs cannot leave the
 * workout marked in progress.
 */
internal fun clearCompletedWorkoutExitState(
    preferences: SharedPreferences,
    cancelNotification: () -> Unit,
    clearCompletionSignal: () -> Unit,
) {
    clearWorkoutInProgressState(preferences, cancelNotification)
    clearCompletionSignal()
}

@OptIn(ExperimentalCoroutinesApi::class, ExperimentalFoundationApi::class)
@Composable
fun WorkoutScreen(
    appViewModel: AppViewModel,
    workoutViewModel: WorkoutViewModel,
    hapticsViewModel: HapticsViewModel
)
{
    val context = LocalContext.current
    val resources = LocalResources.current
    val timedCueEvent by workoutViewModel.timedCueEvent.collectAsState()
    LaunchedEffect(timedCueEvent?.id) {
        timedCueEvent?.let { event ->
            workoutViewModel.consumeTimedCue(event.id)?.let { text ->
                hapticsViewModel.doHardVibration()
                workoutViewModel.lightScreenUp()
                android.widget.Toast.makeText(context, text, android.widget.Toast.LENGTH_LONG).show()
            }
        }
    }
    val screenState by workoutViewModel.screenState.collectAsState()
    val workoutState = screenState.workoutState
    val completionPushState by workoutViewModel.completionPushState.collectAsState()
    val leaveDecision = resolveWorkoutLeaveDecision(workoutState, completionPushState)
    val timerUiStates by workoutViewModel.workoutTimerService.timerUiStates.collectAsState()
    val activeTimerUiState = when (workoutState) {
        is WorkoutState.Rest -> timerUiStates[workoutState.set.id]
        is WorkoutState.Set -> timerUiStates[workoutState.set.id]
        else -> null
    }
    val notificationTimerUiState = activeTimerUiState?.copy(
        isRunning = activeTimerUiState.isRunning && !screenState.isPaused,
    )
    val selectedWorkout = screenState.selectedWorkout
    val cyclingSource = remember(context, workoutViewModel) {
        BleCyclingPowerSource(context, workoutViewModel::registerCyclingPower)
    }
    val cyclingReading by cyclingSource.reading.collectAsState()
    val cyclingDisplay by workoutViewModel.cyclingPowerDisplay.collectAsState()
    var cyclingDisplayMode by remember(selectedWorkout.id, workoutViewModel.workoutStore.cyclingPowerDisplayMode) {
        mutableStateOf(workoutViewModel.workoutStore.cyclingPowerDisplayMode)
    }
    val cyclingStatus by cyclingSource.status.collectAsState()
    val configuredPowerName = workoutViewModel.workoutStore.cyclingPowerDeviceName
    val cyclingName = configuredPowerName?.trim()?.takeIf { it.isNotEmpty() }
    var cyclingDevice by remember(selectedWorkout.id, configuredPowerName) {
        mutableStateOf(CyclingPowerPreferences.deviceForProfile(context, configuredPowerName))
    }
    val cyclingActive = selectedWorkout.cyclingPowerEnabled && workoutState !is WorkoutState.Completed
    val hasCyclingTarget = cyclingDevice != null || cyclingName != null
    val manualFtp = workoutViewModel.workoutStore.cyclingFtpWatts
    val ftpWatts by produceState<Int?>(manualFtp, selectedWorkout.id, cyclingActive && hasCyclingTarget, manualFtp) {
        value = if (cyclingActive && hasCyclingTarget) workoutViewModel.effectiveCyclingFtpWatts() else null
    }
    var showCyclingPicker by remember(selectedWorkout.id, cyclingActive, hasCyclingTarget) {
        mutableStateOf(cyclingActive && !hasCyclingTarget)
    }
    // Once power setup finishes, a radio drop must not hold up the workout again.
    var powerPreparationDone by remember(selectedWorkout.id, cyclingActive) { mutableStateOf(false) }
    LaunchedEffect(cyclingActive, cyclingStatus) {
        if (cyclingActive && cyclingStatus == CyclingPowerStatus.STREAMING) powerPreparationDone = true
    }
    val powerPreparationPending = cyclingActive && !powerPreparationDone &&
        (showCyclingPicker || hasCyclingTarget)
    val cyclingBattery by cyclingSource.batteryPercent.collectAsState()
    val cyclingLabel = cyclingDevice?.name ?: cyclingName
    val connectedPowerMeter = if (cyclingActive && cyclingLabel != null &&
        (cyclingStatus == CyclingPowerStatus.STREAMING || cyclingStatus == CyclingPowerStatus.SUBSCRIBED)
    ) listOf(ConnectedSensor(cyclingLabel, cyclingBattery)) else emptyList()
    var cyclingPermissionDenied by remember(selectedWorkout.id) { mutableStateOf(false) }
    fun connectCyclingTarget() {
        val device = cyclingDevice
        if (device != null) cyclingSource.connect(device.address, cyclingName)
        else if (cyclingName != null) cyclingSource.connectByName(cyclingName)
    }
    val cyclingPermission = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) {
        cyclingPermissionDenied = BleCyclingPowerSource.missingPermissions(context).isNotEmpty()
        if (cyclingActive && hasCyclingTarget && !cyclingPermissionDenied) connectCyclingTarget()
    }
    fun requestCyclingConnection() {
        val missing = BleCyclingPowerSource.missingPermissions(context)
        if (missing.isEmpty()) connectCyclingTarget() else cyclingPermission.launch(missing.toTypedArray())
    }
    DisposableEffect(cyclingSource, cyclingActive, cyclingDevice, cyclingName, showCyclingPicker) {
        if (cyclingActive && !showCyclingPicker && hasCyclingTarget) requestCyclingConnection()
        onDispose { cyclingSource.close() }
    }
    if (showCyclingPicker && cyclingActive) {
        CyclingPowerPickerDialog(
            source = cyclingSource,
            onSelect = { device ->
                CyclingPowerPreferences.select(context, device, configuredPowerName)
                cyclingDevice = device
                showCyclingPicker = false
            },
            onDismiss = { showCyclingPicker = false },
        )
    }
    val isPaused = screenState.isPaused
    val isSessionHydrationInFlight by workoutViewModel.isSessionHydrationInFlightFlow.collectAsState()
    val polarHeartRateViewModel: PolarHeartRateViewModel = viewModel()
    val whoopHeartRateViewModel: WhoopHeartRateViewModel = viewModel()
    // Phone counterpart of the watch: every enabled strap connects and records at once. The
    // workout's default source (or the first strap when the default is the watch) gates the start.
    val externalControllersBySource: Map<HeartRateSource, ExternalHeartRateController> =
        selectedWorkout.enabledHeartRateSources.mapNotNull { source ->
            when (source) {
                HeartRateSource.POLAR_BLE -> source to polarHeartRateViewModel
                HeartRateSource.WHOOP_BLE -> source to whoopHeartRateViewModel
                HeartRateSource.WATCH_SENSOR -> null
            }
        }.toMap()
    val primaryHeartRateSource = selectedWorkout.heartRateSource.takeIf { it in externalControllersBySource }
        ?: externalControllersBySource.keys.firstOrNull()
    val externalHeartRateController = primaryHeartRateSource?.let { externalControllersBySource[it] }
    val activeHeartRateSource by workoutViewModel.activeHeartRateSource.collectAsState()
    val availableHeartRateSources by workoutViewModel.availableHeartRateSources.collectAsState()
    val activeHeartRateController = externalControllersBySource[activeHeartRateSource]
        ?: externalHeartRateController
    val externalHeartRate by (
        activeHeartRateController?.heartRate?.collectAsState()
            ?: remember { mutableStateOf<Int?>(null) }
        )
    val externalConnectionState by (
        externalHeartRateController?.connectionState?.collectAsState()
            ?: remember { mutableStateOf<ExternalHeartRateConnectionState>(ExternalHeartRateConnectionState.Idle) }
        )
    var externalHeartRateSkipped by remember(selectedWorkout.id) { mutableStateOf(false) }
    val bluetoothPermissionLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestMultiplePermissions(),
    ) { permissions ->
        if (!externalHeartRateSkipped &&
            permissions[Manifest.permission.BLUETOOTH_SCAN] == true &&
            permissions[Manifest.permission.BLUETOOTH_CONNECT] == true
        ) {
            externalControllersBySource.values.forEach { it.connect() }
        }
    }
    val notificationPermissionLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestPermission(),
    ) { granted ->
        if (granted) showActiveWorkoutNotification(context, notificationTimerUiState)
    }

    LaunchedEffect(selectedWorkout.id) {
        if (
            ContextCompat.checkSelfPermission(
                context,
                Manifest.permission.POST_NOTIFICATIONS,
            ) == PackageManager.PERMISSION_GRANTED
        ) {
            showActiveWorkoutNotification(context)
        } else {
            notificationPermissionLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
        }
    }
    LaunchedEffect(workoutState is WorkoutState.Completed) {
        if (workoutState is WorkoutState.Completed) {
            cancelActiveWorkoutNotification(context)
        }
    }
    LaunchedEffect(
        notificationTimerUiState?.setId,
        notificationTimerUiState?.timerType,
        notificationTimerUiState?.isRunning,
        notificationTimerUiState?.startValue,
    ) {
        showActiveWorkoutNotification(
            context = context,
            timerUiState = notificationTimerUiState,
        )
    }

    LaunchedEffect(selectedWorkout.id, externalControllersBySource.keys, externalHeartRateSkipped) {
        if (externalControllersBySource.isEmpty() || externalHeartRateSkipped) return@LaunchedEffect
        externalControllersBySource.forEach { (source, controller) ->
            controller.initialize(
                context = context,
                config = workoutViewModel.getExternalHeartRateConfig(source),
            )
        }
        if (hasBluetoothPermission(context)) {
            externalControllersBySource.values.forEach { it.connect() }
        } else {
            bluetoothPermissionLauncher.launch(
                arrayOf(Manifest.permission.BLUETOOTH_SCAN, Manifest.permission.BLUETOOTH_CONNECT),
            )
        }
    }

    DisposableEffect(externalControllersBySource.keys) {
        val controllers = externalControllersBySource.values.toList()
        onDispose { controllers.forEach { it.disconnect() } }
    }

    LaunchedEffect(externalControllersBySource.keys, externalHeartRateSkipped) {
        if (externalHeartRateSkipped) return@LaunchedEffect
        // The of-record source follows the workout config until the user switches it live.
        primaryHeartRateSource?.let(workoutViewModel::setActiveHrSource)
        externalControllersBySource.values.forEach { controller ->
            launch {
                controller.connectionState.collect { connection ->
                    val streaming = connection is ExternalHeartRateConnectionState.Streaming
                    workoutViewModel.setHrSourceAvailable(controller.source, streaming)
                    // The phone has no wrist sensor to fall back to or switch to.
                    if (streaming) {
                        workoutViewModel.setHrSourceAvailable(HeartRateSource.WATCH_SENSOR, false)
                    }
                }
            }
            launch {
                controller.samples.collect { sample ->
                    workoutViewModel.registerHeartBeat(sample.bpm, sample.rrMs, source = controller.source)
                }
            }
        }
    }

    DisposableEffect(workoutViewModel) {
        workoutViewModel.setSupersetCueHook { hapticsViewModel.doHardVibrationTwiceWithBeep() }
        onDispose { workoutViewModel.setSupersetCueHook(null) }
    }

    val lifecycleScope = rememberCoroutineScope()
    LifecycleObserver(
        onStopped = {
            // Persist timer progress even if the process is killed while backgrounded.
            lifecycleScope.launch { workoutViewModel.flushTimerState() }
        },
    )

    var showWorkoutInProgressDialog by remember { mutableStateOf(false) }
    val isCustomDialogOpen = screenState.isCustomDialogOpen
    var isWorkoutNameMarqueeEnabled by remember(selectedWorkout.id) { mutableStateOf(false) }
    val restSetId = (workoutState as? WorkoutState.Rest)?.set?.id
    var isRestTimerPageVisible by remember(restSetId) { mutableStateOf(true) }
    val activeSetId = (workoutState as? WorkoutState.Set)?.set?.id
    var isExerciseDetailPageVisible by remember(activeSetId) { mutableStateOf(true) }

    val requestLeave: () -> Unit = {
        when (leaveDecision) {
            WorkoutLeaveDecision.CONFIRM_LEAVE -> {
                if (!isCustomDialogOpen && !showWorkoutInProgressDialog) {
                    showWorkoutInProgressDialog = true
                    workoutViewModel.pauseWorkout()
                    workoutViewModel.lightScreenUp()
                }
            }
            WorkoutLeaveDecision.EXIT_AFTER_COMPLETION -> {
                clearCompletedWorkoutExitState(
                    preferences = context.getSharedPreferences("workout_state", Context.MODE_PRIVATE),
                    cancelNotification = { cancelActiveWorkoutNotification(context) },
                    clearCompletionSignal = { workoutViewModel.clearCompletionPushCompleted() },
                )
                appViewModel.initScreenData(ScreenData.Workouts(0))
            }
            WorkoutLeaveDecision.BLOCK_UNTIL_COMPLETION_SAVED -> Unit
        }
    }

    val heartRateChart: @Composable (Float?, Float?) -> Unit = { lowerBound, upperBound ->
        if (externalHeartRateController != null && !externalHeartRateSkipped) {
            HeartRateLinearChart(
                heartRate = externalHeartRate ?: 0,
                age = screenState.userAge,
                measuredMaxHeartRate = screenState.measuredMaxHeartRate,
                restingHeartRate = screenState.restingHeartRate,
                lowerBoundMaxHRPercent = lowerBound,
                upperBoundMaxHRPercent = upperBound,
                modifier = Modifier
                    .fillMaxWidth()
                    .clickable(enabled = availableHeartRateSources.size > 1) {
                        val next = (availableHeartRateSources.indexOf(activeHeartRateSource) + 1) %
                            availableHeartRateSources.size
                        workoutViewModel.setActiveHrSource(availableHeartRateSources[next])
                        hapticsViewModel.doGentleVibration()
                    }
                    .padding(horizontal = 16.dp, vertical = 8.dp),
            )
        }
    }

    BackHandler(true) {
        requestLeave()
    }

    val failedCompletionForSession = (workoutState as? WorkoutState.Completed)?.let { completed ->
        (completionPushState as? CompletionPushState.Failed)
            ?.takeIf { it.matchesSession(completed.startWorkoutTime) }
    }
    if (failedCompletionForSession != null) {
        // The completion screen owns its normal retry affordance; this keeps an explicit
        // retry reachable from the generic screen shell and blocks exiting until it succeeds.
        StandardDialog(
            onDismissRequest = {},
            title = stringResource(R.string.loc_workout_completed_title),
            body = { Text(stringResource(R.string.workout_save_failed_retry)) },
            confirmText = stringResource(R.string.history_retry),
            onConfirm = {
                        workoutViewModel.pushAndStoreWorkoutData(
                            isDone = true,
                            context = context,
                            endReason = workoutViewModel.resolveCompletionEndReasonForPersistence(),
                        )
            },
            showDismiss = false,
        )
    }

    val enableDimming = screenState.enableDimming
    val dimmedScreenBrightness by workoutViewModel.dimmedScreenBrightness
    LaunchedEffect(workoutViewModel) {
        workoutViewModel.setDimmedScreenBrightness(
            WorkoutDisplayPreferences.getDimmedScreenBrightness(context)
        )
    }
    // Heart rate of a run is sampled here so it keeps accruing on other pages. A run left behind
    // by skipping or finishing early is released.
    val runState by PhoneRunTracker.state.collectAsState()
    LaunchedEffect(runState.setId, runState.running, (workoutState as? WorkoutState.Set)?.set?.id) {
        if (!runState.running) return@LaunchedEffect
        if ((workoutState as? WorkoutState.Set)?.set?.id != runState.setId) {
            PhoneRunTracker.stop(context)
            return@LaunchedEffect
        }
        while (true) {
            val active = PhoneRunTracker.state.value
            if (active.running && !active.paused && active.setId != null) {
                workoutViewModel.updateRunningCues(active.setId, active.startedAtRealtime, active.elapsedMillis())
            }
            PhoneRunTracker.addHeartRate(workoutViewModel.latestHeartRateBpm.value)
            delay(1000)
        }
    }
    val discardWorkout: () -> Unit = {
        PhoneRunTracker.stop(context)
        // Freeze timers so a pending rest or set end cannot save the discarded session again.
        workoutViewModel.pauseWorkout()
        workoutViewModel.discardIncompleteWorkout()
        clearWorkoutInProgressState(
            preferences = context.getSharedPreferences("workout_state", Context.MODE_PRIVATE),
            cancelNotification = { cancelActiveWorkoutNotification(context) },
        )
        appViewModel.goBack()
        appViewModel.triggerUpdate()
    }
    CompositionLocalProvider(LocalDiscardWorkout provides discardWorkout) {
    KeepOn(
        appViewModel = workoutViewModel,
        enableDimming = enableDimming,
        dimmedScreenBrightness = dimmedScreenBrightness,
    ) {
        BoxWithConstraints(
            modifier = Modifier
                .fillMaxSize()
                .statusBarsPadding()
                .navigationBarsPadding(),
        ) {
            val contentHorizontalPadding = if (maxWidth >= 600.dp) 16.dp else 8.dp
            Column(modifier = Modifier.fillMaxSize()) {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .height(52.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    IconButton(
                        modifier = Modifier.size(52.dp),
                        onClick = {
                            requestLeave()
                        },
                    ) {
                        Icon(
                            imageVector = Icons.Default.Close,
                            contentDescription = stringResource(R.string.workout_leave_cd),
                            tint = MaterialTheme.colorScheme.onBackground,
                        )
                    }
                    val timer = workoutViewModel.activeSupersetTimer.collectAsState().value
                    val restState = workoutState as? WorkoutState.Rest
                    val setState = workoutState as? WorkoutState.Set
                    val isTimedSet = setState?.currentSetData?.let { setData ->
                        setData is TimedDurationSetData || setData is EnduranceSetData
                    } == true
                    if (restState != null && !isRestTimerPageVisible) {
                        MobileRestTimerHeader(
                            modifier = Modifier.weight(1f),
                            state = restState,
                            viewModel = workoutViewModel,
                        )
                    } else if (setState != null && isTimedSet && !isExerciseDetailPageVisible) {
                        MobileSetTimerHeader(
                            modifier = Modifier.weight(1f),
                            state = setState,
                            viewModel = workoutViewModel,
                        )
                    } else if (timer != null && (restState != null || setState != null)) {
                        MobileSupersetTimerHeader(
                            modifier = Modifier.weight(1f),
                            timer = timer,
                            viewModel = workoutViewModel,
                        )
                    } else {
                        Text(
                            text = selectedWorkout.name,
                            modifier = Modifier
                                .weight(1f)
                                .padding(horizontal = 8.dp)
                                .then(
                                    if (isWorkoutNameMarqueeEnabled) {
                                        Modifier.basicMarquee(iterations = Int.MAX_VALUE)
                                    } else {
                                        Modifier
                                    }
                                )
                                .clickable {
                                    isWorkoutNameMarqueeEnabled = !isWorkoutNameMarqueeEnabled
                                    hapticsViewModel.doGentleVibration()
                                },
                            style = MaterialTheme.typography.titleLarge.copy(fontWeight = FontWeight.SemiBold),
                            color = MaterialTheme.colorScheme.onBackground,
                            textAlign = TextAlign.Center,
                            maxLines = 1,
                            softWrap = false,
                            overflow = if (isWorkoutNameMarqueeEnabled) {
                                TextOverflow.Clip
                            } else {
                                TextOverflow.Ellipsis
                            },
                        )
                    }
                    Box(modifier = Modifier.size(52.dp))
                }
            if (workoutState is WorkoutState.Set || workoutState is WorkoutState.Rest ||
                workoutState is WorkoutState.CalibrationLoadSelection ||
                workoutState is WorkoutState.CalibrationRIRSelection ||
                workoutState is WorkoutState.AutoRegulationRIRSelection
            ) {
                WorkoutProgressBar(viewModel = workoutViewModel, state = workoutState)
            }
            val stateTypeKey = remember(workoutState) {
                when (workoutState) {
                    is WorkoutState.Preparing -> "Preparing"
                    is WorkoutState.Set -> "Set"
                    is WorkoutState.Rest -> "Rest"
                    is WorkoutState.Completed -> "Completed"
                    is WorkoutState.CalibrationLoadSelection -> "CalibrationLoadSelection"
                    is WorkoutState.CalibrationRIRSelection -> "CalibrationRIRSelection"
                    is WorkoutState.AutoRegulationRIRSelection -> "AutoRegulationRIRSelection"
                }
            }

            @Suppress("UnusedContentLambdaTargetStateParameter")
            AnimatedContent(
                modifier = Modifier
                    .weight(1f)
                    .fillMaxWidth()
                    .padding(horizontal = contentHorizontalPadding)
                    .padding(top = 12.dp, bottom = 4.dp),
                targetState = stateTypeKey to workoutState,
                contentKey = { (typeKey, _) -> typeKey },
                transitionSpec = {
                    EnterTransition.None togetherWith ExitTransition.None
                }, label = "",
                contentAlignment = Alignment.Center
            ) { (_, animatedWorkoutState) ->
                when (val state = animatedWorkoutState) {
                    is WorkoutState.CalibrationLoadSelection -> {
                        CalibrationPager(
                            setState = remember(state) {
                                calibrationControlsSet(
                                    state.exerciseId, state.calibrationSet, state.setIndex, state.currentSetDataState,
                                    state.equipmentId, state.currentBodyWeight,
                                )
                            },
                            viewModel = workoutViewModel,
                            hapticsViewModel = hapticsViewModel,
                            onLeaveWorkout = requestLeave,
                        ) {
                            CalibrationLoadScreen(
                                viewModel = workoutViewModel,
                                hapticsViewModel = hapticsViewModel,
                                state = state
                            )
                        }
                    }
                    is WorkoutState.CalibrationRIRSelection -> {
                        CalibrationPager(
                            setState = remember(state) {
                                calibrationControlsSet(
                                    state.exerciseId, state.calibrationSet, state.setIndex, state.currentSetDataState,
                                    state.equipmentId, state.currentBodyWeight,
                                )
                            },
                            viewModel = workoutViewModel,
                            hapticsViewModel = hapticsViewModel,
                            onLeaveWorkout = requestLeave,
                        ) {
                            CalibrationRIRScreen(
                                viewModel = workoutViewModel,
                                hapticsViewModel = hapticsViewModel,
                                state = state
                            )
                        }
                    }
                    is WorkoutState.AutoRegulationRIRSelection -> {
                        CalibrationPager(
                            setState = remember(state) {
                                calibrationControlsSet(
                                    state.exerciseId, state.workSet, state.setIndex, state.currentSetDataState,
                                    state.equipmentId, state.currentBodyWeight, isAutoRegulation = true,
                                )
                            },
                            viewModel = workoutViewModel,
                            hapticsViewModel = hapticsViewModel,
                            onLeaveWorkout = requestLeave,
                        ) {
                            AutoRegulationRIRScreen(
                                viewModel = workoutViewModel,
                                hapticsViewModel = hapticsViewModel,
                                state = state
                            )
                        }
                    }
                    is WorkoutState.Preparing -> {
                        var currentMillis by remember { mutableIntStateOf(0) }
                        var hasTriggeredNextState by remember { mutableStateOf(false) }
                        val isExternalHeartRateRequired = externalHeartRateController != null &&
                            !externalHeartRateSkipped
                        val isExternalHeartRateReady =
                            externalConnectionState is ExternalHeartRateConnectionState.Streaming
                        val canSkipExternalHeartRate = isExternalHeartRateRequired &&
                            !isExternalHeartRateReady &&
                            (currentMillis >= 30_000 ||
                                externalConnectionState is ExternalHeartRateConnectionState.Error)

                        LaunchedEffect(Unit) {
                            while (true) {
                                delay(1000)
                                currentMillis += 1000
                            }
                        }

                        // Every enabled strap that is live, then the power meter.
                        val connectedSensors = externalControllersBySource.entries.mapNotNull { (source, controller) ->
                            key(source) {
                                val connection by controller.connectionState.collectAsState()
                                val battery by controller.batteryPercent.collectAsState()
                                (connection as? ExternalHeartRateConnectionState.Streaming)
                                    ?.let { ConnectedSensor(it.deviceLabel, battery) }
                            }
                        } + connectedPowerMeter
                        var showConnected by remember { mutableStateOf(false) }
                        var connectedShown by remember { mutableStateOf(false) }
                        LaunchedEffect(showConnected) {
                            if (showConnected) {
                                delay(SENSORS_CONNECTED_DISPLAY_MS)
                                connectedShown = true
                            }
                        }

                        LaunchedEffect(
                            connectedShown,
                            state,
                            state.dataLoaded,
                            currentMillis,
                            isPaused,
                            showWorkoutInProgressDialog,
                            screenState.hasWorkoutRecord,
                            isSessionHydrationInFlight,
                            isExternalHeartRateRequired,
                            isExternalHeartRateReady,
                            powerPreparationPending,
                        ) {
                            if (hasTriggeredNextState) {
                                return@LaunchedEffect
                            }

                            val isReady = state.dataLoaded &&
                                currentMillis >= 3000 &&
                                !powerPreparationPending &&
                                (!isExternalHeartRateRequired || isExternalHeartRateReady) &&
                                !isSessionHydrationInFlight

                            // Check if workout was explicitly started before auto-progressing
                            val prefs = context.getSharedPreferences("workout_state", Context.MODE_PRIVATE)
                            val isWorkoutInProgress = prefs.getBoolean("isWorkoutInProgress", false)

                            // The baseline workout record is created by setWorkoutStart(), so its
                            // absence cannot be used as a prerequisite for starting the session.
                            if (isReady && isWorkoutInProgress && !isPaused && !showWorkoutInProgressDialog) {
                                if (!workoutViewModel.isCurrentPreparingState(state)) {
                                    hasTriggeredNextState = true
                                    return@LaunchedEffect
                                }
                                if (connectedSensors.isNotEmpty() && !connectedShown) {
                                    showConnected = true
                                    return@LaunchedEffect
                                }
                                hasTriggeredNextState = true

                                workoutViewModel.lightScreenUp()
                                if (screenState.hasWorkoutRecord) {
                                    workoutViewModel.finishPreparedResume()
                                } else {
                                    workoutViewModel.setWorkoutStart()
                                }
                            }
                        }

                        Box(
                            modifier = Modifier
                                .fillMaxSize(),
                            contentAlignment = Alignment.Center
                        ) {
                            if (showConnected) {
                                SensorsConnectedScreen(connectedSensors)
                            } else if (powerPreparationPending) {
                                CyclingPowerConnecting(
                                    status = if (cyclingPermissionDenied) {
                                        CyclingPowerStatus.PERMISSION_REQUIRED
                                    } else cyclingStatus,
                                    onSkip = { powerPreparationDone = true },
                                )
                            } else if (!isExternalHeartRateRequired) {
                                Column(
                                    horizontalAlignment = Alignment.CenterHorizontally,
                                    verticalArrangement = Arrangement.spacedBy(16.dp),
                                ) {
                                    AppCircularLoadingIndicator()
                                    Text(
                                        text = stringResource(R.string.workout_starting),
                                        style = MaterialTheme.typography.titleLarge,
                                        textAlign = TextAlign.Center,
                                    )
                                }
                            } else {
                                Column(
                                    horizontalAlignment = Alignment.CenterHorizontally,
                                    verticalArrangement = Arrangement.spacedBy(16.dp),
                                ) {
                                    AppCircularLoadingIndicator()
                                    Text(
                                        text = stringResource(
                                            R.string.workout_getting_source_ready,
                                            externalHeartRateController.source.localizedLabel(context),
                                        ),
                                        style = MaterialTheme.typography.titleLarge,
                                        textAlign = TextAlign.Center,
                                    )
                                    Text(
                                        text = when (val connection = externalConnectionState) {
                                            ExternalHeartRateConnectionState.Idle ->
                                                stringResource(R.string.workout_preparing_connection)
                                            is ExternalHeartRateConnectionState.Connecting ->
                                                connection.message
                                            is ExternalHeartRateConnectionState.Streaming ->
                                                stringResource(R.string.workout_streaming_from, connection.deviceLabel)
                                            is ExternalHeartRateConnectionState.Error ->
                                                connection.message
                                        },
                                        style = MaterialTheme.typography.bodyLarge,
                                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                                        textAlign = TextAlign.Center,
                                    )
                                    if (canSkipExternalHeartRate) {
                                        Button(
                                            onClick = {
                                                externalHeartRateSkipped = true
                                                externalControllersBySource.values.forEach { it.disconnect() }
                                                hapticsViewModel.doGentleVibration()
                                            },
                                        ) {
                                            Text(stringResource(R.string.workout_skip))
                                        }
                                    }
                                }
                            }
                        }
                    }

                    is WorkoutState.Set -> {
                        ExerciseScreen(
                            workoutViewModel,
                            hapticsViewModel,
                            state,
                            powerPage = if (cyclingActive) ({
                                val power = cyclingReading
                                val step = workoutViewModel.exercisesById[state.exerciseId]
                                val showFtp = step?.hasPowerIndicator(cyclingActive, hasCyclingTarget, ftpWatts) == true
                                val target = if (showFtp) step.resolvedPowerTarget(ftpWatts) else step?.cyclingPowerTarget
                                val displayWatts = when (cyclingDisplayMode) {
                                    CyclingPowerDisplayMode.INSTANTANEOUS -> power?.measurement?.watts
                                    CyclingPowerDisplayMode.THREE_SECOND -> cyclingDisplay.threeSecondWatts
                                    CyclingPowerDisplayMode.EXERCISE_AVERAGE ->
                                        cyclingDisplay.exerciseAverages[state.exerciseId]
                                }
                                CyclingPowerPage(
                                    watts = if (power == null) null else displayWatts,
                                    ftpWatts = ftpWatts.takeIf { showFtp },
                                    target = target,
                                    hasReading = power != null,
                                    displayLabel = stringResource(cyclingDisplayMode.labelRes()).uppercase(),
                                    statusText = stringResource(
                                        if (cyclingPermissionDenied) R.string.cycling_power_permission
                                        else cyclingStatus.statusRes()
                                    ),
                                    targetText = target?.let {
                                        if (power == null || displayWatts == null) {
                                            stringResource(R.string.cycling_power_target_range, it.minimumWatts, it.maximumWatts)
                                        } else {
                                            val status = when (it.classify(displayWatts)) {
                                                CyclingPowerTargetStatus.BELOW -> R.string.cycling_power_below
                                                CyclingPowerTargetStatus.IN_RANGE -> R.string.cycling_power_in_range
                                                CyclingPowerTargetStatus.ABOVE -> R.string.cycling_power_above
                                            }
                                            stringResource(R.string.cycling_power_target_status,
                                                stringResource(status), it.minimumWatts, it.maximumWatts)
                                        }
                                    },
                                    cadence = power?.cadenceRpm?.toInt()?.toString() ?: "—",
                                    leftBalance = power?.measurement?.leftBalancePercent?.toInt(),
                                    onChangeDisplayMode = {
                                        val modes = CyclingPowerDisplayMode.entries
                                        cyclingDisplayMode = modes[(cyclingDisplayMode.ordinal + 1) % modes.size]
                                        hapticsViewModel.doGentleVibration()
                                    },
                                    onRetry = {
                                        if (!hasCyclingTarget || cyclingStatus in setOf(
                                                CyclingPowerStatus.AMBIGUOUS, CyclingPowerStatus.RETRYING,
                                                CyclingPowerStatus.FAILED, CyclingPowerStatus.UNSUPPORTED,
                                            )
                                        ) {
                                            cyclingSource.close()
                                            showCyclingPicker = true
                                        } else requestCyclingConnection()
                                    },
                                )
                            }) else null,
                            hearthRateChart = {
                                heartRateChart(state.lowerBoundMaxHRPercent, state.upperBoundMaxHRPercent)
                            },
                            onLeaveWorkout = {
                                showWorkoutInProgressDialog = true
                                workoutViewModel.pauseWorkout()
                                workoutViewModel.lightScreenUp()
                            },
                            onExerciseDetailPageVisibilityChanged = { isVisible ->
                                isExerciseDetailPageVisible = isVisible
                            },
                        )
                    }

                    is WorkoutState.Rest -> {
                        RestScreen(
                            workoutViewModel,
                            hapticsViewModel,
                            state,
                            { heartRateChart(null, null) },
                            onTimerEnd = {
                                // Rotating EMOM hold rest: the cadence boundary advances.
                                if (!state.isCadenceHold) {
                                    if (!isAppInForeground()) {
                                        showTimerCompletedNotification(
                                            context = context,
                                            title = resources.getString(R.string.workout_rest_finished),
                                            message = resources.getString(R.string.workout_time_for_next_set),
                                        )
                                    }
                                    workoutViewModel.storeSetData()
                                    val isDone = workoutViewModel.isNextStateCompleted()
                                    if (isDone) {
                                        // Show the completion screen immediately; the shared
                                        // single completion push still gates its exit.
                                        workoutViewModel.pushAndStoreWorkoutData(isDone = true, context = context)
                                        workoutViewModel.goToNextState()
                                        workoutViewModel.lightScreenUp()
                                    } else {
                                        workoutViewModel.pushAndStoreWorkoutData(isDone = false, context = context) {
                                            workoutViewModel.goToNextState()
                                            workoutViewModel.lightScreenUp()
                                        }
                                    }
                                }
                            },
                            onLeaveWorkout = {
                                showWorkoutInProgressDialog = true
                                workoutViewModel.pauseWorkout()
                                workoutViewModel.lightScreenUp()
                            },
                            onRestTimerPageVisibilityChanged = { isVisible ->
                                isRestTimerPageVisible = isVisible
                            },
                        )
                    }

                    is WorkoutState.Completed -> {
                        WorkoutCompleteScreen(
                            appViewModel,
                            workoutViewModel,
                            state,
                            hapticsViewModel
                        )
                    }
                }
            }
            }
        }
    }
        CustomDialogYesOnLongPress(
            show = showWorkoutInProgressDialog,
            title = stringResource(R.string.workout_in_progress),
            handleYesClick = {
                hapticsViewModel.doGentleVibration()

                // The session may have reached Completed while this dialog was open. The
                // generic exit must not bypass the completion push/retry gate.
                if (leaveDecision != WorkoutLeaveDecision.CONFIRM_LEAVE) {
                    showWorkoutInProgressDialog = false
                    return@CustomDialogYesOnLongPress
                }

                clearWorkoutInProgressState(
                    preferences = context.getSharedPreferences("workout_state", Context.MODE_PRIVATE),
                    cancelNotification = { cancelActiveWorkoutNotification(context) },
                )

                PhoneRunTracker.stop(context)
                appViewModel.goBack()
                appViewModel.triggerUpdate()

                showWorkoutInProgressDialog = false
            },
            handleNoClick = {
                hapticsViewModel.doGentleVibration()
                showWorkoutInProgressDialog = false
                if (leaveDecision == WorkoutLeaveDecision.CONFIRM_LEAVE) {
                    workoutViewModel.resumeWorkout()
                }
            },
            closeTimerInMillis = 5000,
            handleOnAutomaticClose = {
                showWorkoutInProgressDialog = false
                if (leaveDecision == WorkoutLeaveDecision.CONFIRM_LEAVE) {
                    workoutViewModel.resumeWorkout()
                }
            },
            holdTimeInMillis = 1000,
            onVisibilityChange = { isVisible ->
                if (isVisible) {
                    workoutViewModel.setDimming(false)
                } else {
                    workoutViewModel.reEvaluateDimmingForCurrentState()
                }
            }
        )
    }
}
