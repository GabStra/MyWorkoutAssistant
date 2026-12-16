package com.gabstra.myworkoutassistant.screens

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
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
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
import com.gabstra.myworkoutassistant.shared.HeartRateSource
import com.gabstra.myworkoutassistant.shared.workout.completion.CompletionPushState
import com.gabstra.myworkoutassistant.shared.workout.completion.matchesSession
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutState
import com.gabstra.myworkoutassistant.shared.setdata.RestSetData
import com.gabstra.myworkoutassistant.shared.setdata.EnduranceSetData
import com.gabstra.myworkoutassistant.shared.setdata.TimedDurationSetData
import com.gabstra.myworkoutassistant.shared.viewmodels.WorkoutViewModel
import com.gabstra.myworkoutassistant.workout.CustomDialogYesOnLongPress
import com.gabstra.myworkoutassistant.workout.CalibrationLoadScreen
import com.gabstra.myworkoutassistant.workout.AutoRegulationRIRScreen
import com.gabstra.myworkoutassistant.workout.CalibrationRIRScreen
import com.gabstra.myworkoutassistant.workout.ExerciseScreen
import com.gabstra.myworkoutassistant.workout.KeepOn
import com.gabstra.myworkoutassistant.workout.HeartRateLinearChart
import com.gabstra.myworkoutassistant.workout.WorkoutDisplayPreferences
import com.gabstra.myworkoutassistant.workout.LoadingText
import com.gabstra.myworkoutassistant.workout.RestScreen
import com.gabstra.myworkoutassistant.workout.TimeViewer
import com.gabstra.myworkoutassistant.workout.WorkoutCompleteScreen
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.delay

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
        com.gabstra.myworkoutassistant.shared.cycling.BleCyclingPowerSource(context, workoutViewModel::registerCyclingPower)
    }
    val cyclingReading by cyclingSource.reading.collectAsState()
    val cyclingDisplay by workoutViewModel.cyclingPowerDisplay.collectAsState()
    var cyclingDisplayMode by remember(selectedWorkout.id, workoutViewModel.workoutStore.cyclingPowerDisplayMode) {
        mutableStateOf(workoutViewModel.workoutStore.cyclingPowerDisplayMode)
    }
    val cyclingStatus by cyclingSource.status.collectAsState()
    val cyclingPrefs = remember(context) { context.getSharedPreferences("cycling_power_source", Context.MODE_PRIVATE) }
    val configuredPowerName = workoutViewModel.workoutStore.cyclingPowerDeviceName
    val cyclingName = configuredPowerName?.trim()?.takeIf { it.isNotEmpty() }
    val cyclingAddress = remember(selectedWorkout.id, configuredPowerName) {
        val legacyName = cyclingPrefs.getString("name", null)
        cyclingPrefs.getString("address", null)?.takeIf {
            configuredPowerName == null || (cyclingName != null && legacyName?.trim()?.equals(cyclingName, ignoreCase = true) == true)
        }
    }
    val hasCyclingTarget = cyclingAddress != null || cyclingName != null
    val cyclingActive = selectedWorkout.cyclingPowerEnabled && workoutState !is WorkoutState.Completed
    fun connectCyclingTarget() {
        if (cyclingAddress != null) cyclingSource.connect(cyclingAddress, cyclingName)
        else if (cyclingName != null) cyclingSource.connectByName(cyclingName)
    }
    val cyclingPermission = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) {
        if (cyclingActive && hasCyclingTarget && com.gabstra.myworkoutassistant.shared.cycling.BleCyclingPowerSource.missingPermissions(context).isEmpty()) {
            connectCyclingTarget()
        }
    }
    DisposableEffect(cyclingSource, cyclingActive, cyclingAddress, cyclingName) {
        if (cyclingActive && hasCyclingTarget) {
            val missing = com.gabstra.myworkoutassistant.shared.cycling.BleCyclingPowerSource.missingPermissions(context)
            if (missing.isEmpty()) connectCyclingTarget() else cyclingPermission.launch(missing.toTypedArray())
        }
        onDispose { cyclingSource.close() }
    }
    val isPaused = screenState.isPaused
    val isSessionHydrationInFlight by workoutViewModel.isSessionHydrationInFlightFlow.collectAsState()
    val polarHeartRateViewModel: PolarHeartRateViewModel = viewModel()
    val whoopHeartRateViewModel: WhoopHeartRateViewModel = viewModel()
    val externalHeartRateController: ExternalHeartRateController? = when (selectedWorkout.heartRateSource) {
        HeartRateSource.POLAR_BLE -> polarHeartRateViewModel
        HeartRateSource.WHOOP_BLE -> whoopHeartRateViewModel
        HeartRateSource.WATCH_SENSOR -> null
    }
    val externalHeartRate by (
        externalHeartRateController?.heartRate?.collectAsState()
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
            externalHeartRateController?.connect()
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

    LaunchedEffect(
        selectedWorkout.id,
        selectedWorkout.heartRateSource,
        externalHeartRateController,
        externalHeartRateSkipped,
    ) {
        val controller = externalHeartRateController ?: return@LaunchedEffect
        if (externalHeartRateSkipped) return@LaunchedEffect
        controller.initialize(
            context = context,
            config = workoutViewModel.getExternalHeartRateConfig(selectedWorkout.heartRateSource),
        )
        if (hasBluetoothPermission(context)) {
            controller.connect()
        } else {
            bluetoothPermissionLauncher.launch(
                arrayOf(Manifest.permission.BLUETOOTH_SCAN, Manifest.permission.BLUETOOTH_CONNECT),
            )
        }
    }

    DisposableEffect(externalHeartRateController) {
        onDispose { externalHeartRateController?.disconnect() }
    }

    LaunchedEffect(externalHeartRateController, externalHeartRateSkipped) {
        val controller = externalHeartRateController ?: return@LaunchedEffect
        if (externalHeartRateSkipped) return@LaunchedEffect
        while (true) {
            workoutViewModel.registerHeartBeat(controller.heartRate.value ?: 0)
            delay(1000)
        }
    }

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
            if (cyclingActive) {
                val power = cyclingReading
                val target = (workoutState as? WorkoutState.Set)?.exerciseId
                    ?.let { workoutViewModel.exercisesById[it]?.cyclingPowerTarget }
                val exerciseId = (workoutState as? WorkoutState.Set)?.exerciseId
                val displayWatts = when (cyclingDisplayMode) {
                    com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerDisplayMode.INSTANTANEOUS -> power?.measurement?.watts
                    com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerDisplayMode.THREE_SECOND -> cyclingDisplay.threeSecondWatts
                    com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerDisplayMode.EXERCISE_AVERAGE -> cyclingDisplay.exerciseAverages[exerciseId]
                }
                val targetText = target?.let {
                    if (power == null || displayWatts == null) stringResource(R.string.cycling_power_target_range, it.minimumWatts, it.maximumWatts)
                    else {
                        val status = when (it.classify(displayWatts)) {
                            com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerTargetStatus.BELOW -> R.string.cycling_power_below
                            com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerTargetStatus.IN_RANGE -> R.string.cycling_power_in_range
                            com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerTargetStatus.ABOVE -> R.string.cycling_power_above
                        }
                        stringResource(R.string.cycling_power_target_status, stringResource(status), it.minimumWatts, it.maximumWatts)
                    }
                }
                val failed = cyclingStatus in setOf(
                    com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerStatus.FAILED,
                    com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerStatus.AMBIGUOUS,
                    com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerStatus.UNSUPPORTED,
                    com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerStatus.BLUETOOTH_UNAVAILABLE,
                    com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerStatus.PERMISSION_REQUIRED,
                )
                SeparatedText(
                    text = (if (!hasCyclingTarget) stringResource(R.string.cycling_power_not_selected)
                    else if (cyclingStatus == com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerStatus.AMBIGUOUS) stringResource(R.string.cycling_power_ambiguous)
                    else if (cyclingStatus == com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerStatus.PERMISSION_REQUIRED) stringResource(R.string.cycling_power_permission)
                    else if (failed) stringResource(R.string.cycling_power_unavailable)
                    else if (power == null) stringResource(R.string.cycling_power_waiting) else stringResource(
                        R.string.cycling_power_display_value, stringResource(cyclingDisplayMode.labelRes()), displayWatts?.toString() ?: "—",
                        power.cadenceRpm?.toInt()?.toString() ?: "—",
                        power.measurement.leftBalancePercent?.toInt()?.toString() ?: "—",
                    )) + (targetText?.let { "\n$it" } ?: ""),
                    modifier = Modifier.fillMaxWidth().combinedClickable(
                        enabled = (failed && hasCyclingTarget) || power != null,
                        onClick = {
                            if (failed && hasCyclingTarget) {
                                val missing = com.gabstra.myworkoutassistant.shared.cycling.BleCyclingPowerSource.missingPermissions(context)
                                if (missing.isEmpty()) connectCyclingTarget() else cyclingPermission.launch(missing.toTypedArray())
                            }
                        },
                        onLongClick = if (power != null) ({
                            val modes = com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerDisplayMode.entries
                            cyclingDisplayMode = modes[(cyclingDisplayMode.ordinal + 1) % modes.size]
                            hapticsViewModel.doGentleVibration()
                        }) else null,
                    ),
                    textAlign = TextAlign.Center,
                    style = MaterialTheme.typography.bodyMedium,
                )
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
                        CalibrationLoadScreen(
                            viewModel = workoutViewModel,
                            hapticsViewModel = hapticsViewModel,
                            state = state
                        )
                    }
                    is WorkoutState.CalibrationRIRSelection -> {
                        CalibrationRIRScreen(
                            viewModel = workoutViewModel,
                            hapticsViewModel = hapticsViewModel,
                            state = state
                        )
                    }
                    is WorkoutState.AutoRegulationRIRSelection -> {
                        AutoRegulationRIRScreen(
                            viewModel = workoutViewModel,
                            hapticsViewModel = hapticsViewModel,
                            state = state
                        )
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

                        LaunchedEffect(
                            state,
                            state.dataLoaded,
                            currentMillis,
                            isPaused,
                            showWorkoutInProgressDialog,
                            screenState.hasWorkoutRecord,
                            isSessionHydrationInFlight,
                            isExternalHeartRateRequired,
                            isExternalHeartRateReady,
                        ) {
                            if (hasTriggeredNextState) {
                                return@LaunchedEffect
                            }

                            val isReady = state.dataLoaded &&
                                currentMillis >= 3000 &&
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
                            if (!isExternalHeartRateRequired) {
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
                                            selectedWorkout.heartRateSource.localizedLabel(context),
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
                                                externalHeartRateController.disconnect()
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
                            hearthRateChart = {
                                if (externalHeartRateController != null && !externalHeartRateSkipped) {
                                    HeartRateLinearChart(
                                        heartRate = externalHeartRate ?: 0,
                                        age = screenState.userAge,
                                        measuredMaxHeartRate = screenState.measuredMaxHeartRate,
                                        restingHeartRate = screenState.restingHeartRate,
                                        lowerBoundMaxHRPercent = state.lowerBoundMaxHRPercent,
                                        upperBoundMaxHRPercent = state.upperBoundMaxHRPercent,
                                        modifier = Modifier
                                            .fillMaxWidth()
                                            .padding(horizontal = 16.dp, vertical = 8.dp),
                                    )
                                }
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
                            { },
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
