package com.gabstra.myworkoutassistant.screens

import com.gabstra.myworkoutassistant.composables.ConnectedSensor
import com.gabstra.myworkoutassistant.composables.CyclingFtpIndicator
import com.gabstra.myworkoutassistant.composables.workoutTargetAlert
import com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerDisplayMode
import com.gabstra.myworkoutassistant.shared.cycling.hasPowerIndicator
import com.gabstra.myworkoutassistant.shared.cycling.resolvedPowerTarget
import com.gabstra.myworkoutassistant.shared.datalayer.findExercisePrescription
import androidx.compose.runtime.produceState
import com.gabstra.myworkoutassistant.composables.workout.pages.CompletedReview
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.workoutcomponents.formatReps
import android.content.Context
import android.widget.Toast
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.draw.drawWithContent
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalResources
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalLayoutDirection
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.tooling.preview.Preview
import com.gabstra.myworkoutassistant.preview.WearPreviewDevices
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.LayoutDirection
import androidx.compose.ui.unit.dp
import androidx.compose.ui.zIndex
import androidx.navigation.NavController
import androidx.wear.compose.material3.MaterialTheme
import androidx.wear.compose.material3.Text
import com.gabstra.myworkoutassistant.presentation.theme.numeralMicro
import com.gabstra.myworkoutassistant.MyApplication
import com.gabstra.myworkoutassistant.composables.CustomBackHandler
import com.gabstra.myworkoutassistant.composables.CustomDialogYesOnLongPress
import com.gabstra.myworkoutassistant.composables.HeartRateLive
import com.gabstra.myworkoutassistant.composables.TightNumericText
import com.gabstra.myworkoutassistant.composables.wearWeight
import com.gabstra.myworkoutassistant.presentation.theme.workoutSecondaryContent
import com.gabstra.myworkoutassistant.composables.HeartRateStatus
import com.gabstra.myworkoutassistant.composables.HrStatusBadge
import com.gabstra.myworkoutassistant.composables.LifecycleObserver
import com.gabstra.myworkoutassistant.composables.LocalTopOverlayController
import com.gabstra.myworkoutassistant.composables.TopOverlayHost
import com.gabstra.myworkoutassistant.composables.TutorialOverlay
import com.gabstra.myworkoutassistant.composables.TutorialStep
import com.gabstra.myworkoutassistant.composables.WorkoutPagerLayoutTokens
import com.gabstra.myworkoutassistant.composables.WorkoutStateHeader
import com.gabstra.myworkoutassistant.composables.rememberTopOverlayController
import com.gabstra.myworkoutassistant.composables.rememberWearCoroutineScope
import com.gabstra.myworkoutassistant.data.AppViewModel
import com.gabstra.myworkoutassistant.complications.WorkoutComplication
import com.gabstra.myworkoutassistant.data.isReady
import com.gabstra.myworkoutassistant.data.ExternalHeartRateDeviceController
import com.gabstra.myworkoutassistant.data.HapticsViewModel
import com.gabstra.myworkoutassistant.data.PolarViewModel
import com.gabstra.myworkoutassistant.data.Screen
import com.gabstra.myworkoutassistant.data.SensorDataViewModel
import com.gabstra.myworkoutassistant.data.WhoopHeartRateViewModel
import com.gabstra.myworkoutassistant.services.RunningTrackingService
import com.gabstra.myworkoutassistant.data.cancelWorkoutInProgressNotification
import com.gabstra.myworkoutassistant.data.showTimerCompletedNotification
import com.gabstra.myworkoutassistant.data.showWorkoutInProgressNotification
import com.gabstra.myworkoutassistant.notifications.WorkoutNotificationHelper
import com.gabstra.myworkoutassistant.presentation.theme.MyWorkoutAssistantTheme
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.formatWeight
import com.gabstra.myworkoutassistant.shared.setdata.BodyWeightSetData
import com.gabstra.myworkoutassistant.shared.setdata.EnduranceSetData
import com.gabstra.myworkoutassistant.shared.setdata.RestSetData
import com.gabstra.myworkoutassistant.shared.setdata.TimedDurationSetData
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import com.gabstra.myworkoutassistant.shared.HeartRateSource
import com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerStatus
import com.gabstra.myworkoutassistant.shared.workout.calibration.applyCalibrationRIR
import com.gabstra.myworkoutassistant.shared.workout.calibration.confirmCalibrationLoad
import com.gabstra.myworkoutassistant.shared.workout.display.formatWorkoutDurationSecondsForDisplay
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutState
import com.gabstra.myworkoutassistant.shared.sets.EnduranceSet
import com.gabstra.myworkoutassistant.shared.sets.TimedDurationSet
import com.gabstra.myworkoutassistant.shared.workout.timer.WorkoutTimerService.TimerUiState
import com.gabstra.myworkoutassistant.shared.workout.ui.WorkoutScreenState
import com.gabstra.myworkoutassistant.shared.workout.ui.WorkoutSessionPhase
import com.google.android.horologist.compose.ambient.AmbientAwareTime
import com.google.android.horologist.compose.ambient.AmbientState
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.launch
import java.time.format.DateTimeFormatter
import kotlin.math.sqrt

internal enum class WorkoutPreparationStep { POWER, HEART_RATE }

internal data class WorkoutPhaseRenderModel(
    val loadingMessage: String? = null,
    val showHeader: Boolean = false,
    val preparationStep: WorkoutPreparationStep? = null,
    val renderActiveContent: Boolean = false,
    val renderCompletedContent: Boolean = false,
)

internal fun resolveWorkoutPhaseRenderModel(
    sessionPhase: WorkoutSessionPhase,
    isRefreshing: Boolean,
    reloadingMessage: String,
    resumingMessage: String,
    powerPreparationPending: Boolean = false,
): WorkoutPhaseRenderModel {
    if (isRefreshing) {
        return WorkoutPhaseRenderModel(loadingMessage = reloadingMessage)
    }

    return when (sessionPhase) {
        WorkoutSessionPhase.PREPARING,
        WorkoutSessionPhase.READY -> WorkoutPhaseRenderModel(
            preparationStep = if (powerPreparationPending) {
                WorkoutPreparationStep.POWER
            } else {
                WorkoutPreparationStep.HEART_RATE
            },
        )
        WorkoutSessionPhase.RESUMING -> WorkoutPhaseRenderModel(loadingMessage = resumingMessage)
        WorkoutSessionPhase.ACTIVE -> WorkoutPhaseRenderModel(
            showHeader = true,
            renderActiveContent = true
        )
        WorkoutSessionPhase.COMPLETED -> WorkoutPhaseRenderModel(
            showHeader = true,
            renderCompletedContent = true
        )
    }
}

// Timer ticks drive system surfaces directly, without invalidating the workout composition.
// The complication also observes timer edits and switches format at the one-hour boundary.
@Composable
private fun WorkoutTimerEffects(viewModel: AppViewModel, screenState: WorkoutScreenState) {
    val context = LocalContext.current
    val workoutId = screenState.selectedWorkout.globalId
    val suppress by viewModel.suppressWorkoutNotification.collectAsState()
    val trigger = screenState.enableWorkoutNotificationFlow
    val paused = screenState.isPaused
    val setId = when (val state = screenState.workoutState) {
        is WorkoutState.Rest -> state.set.id
        is WorkoutState.Set -> state.set.id
        else -> null
    }
    val service = viewModel.workoutTimerService
    val timer = remember(service, setId, paused) {
        service.timerUiStates.map { states ->
            val current = setId?.let { states[it] }
            if (paused && current?.isRunning == true) current.copy(isRunning = false) else current
        }
    }

    LaunchedEffect(trigger) {
        if (trigger != null && !suppress) {
            try {
                WorkoutNotificationHelper(context).clearChannelNotifications()
            } catch (exception: Exception) {
                android.util.Log.e("WorkoutScreen", "Error clearing workout notifications", exception)
            }
        }
    }
    LaunchedEffect(workoutId, timer, suppress, trigger) {
        if (suppress) return@LaunchedEffect
        timer.distinctUntilChanged { old, new -> old.sameTimerConfiguration(new) }.collect { state ->
            try {
                showWorkoutInProgressNotification(context, workoutId, state)
            } catch (exception: Exception) {
                android.util.Log.e("WorkoutScreen", "Error updating workout timer notification", exception)
            }
        }
    }
    LaunchedEffect(timer) {
        timer.distinctUntilChanged { old, new ->
            old.sameTimerConfiguration(new) && old?.displaySeconds == new?.displaySeconds
        }.collect { state ->
            try {
                WorkoutComplication.update(context, state)
            } catch (exception: Exception) {
                android.util.Log.e("WorkoutScreen", "Error updating workout complication", exception)
            }
        }
    }
}

private fun TimerUiState?.sameTimerConfiguration(other: TimerUiState?): Boolean =
    this?.setId == other?.setId && this?.timerType == other?.timerType &&
        this?.isRunning == other?.isRunning && this?.startValue == other?.startValue

@OptIn(ExperimentalCoroutinesApi::class)
@Composable
fun WorkoutScreen(
    navController: NavController,
    viewModel : AppViewModel,
    hapticsViewModel: HapticsViewModel,
    hrViewModel: SensorDataViewModel,
    polarViewModel: PolarViewModel,
    whoopHeartRateViewModel: WhoopHeartRateViewModel,
    showHeartRateTutorial: Boolean,
    onDismissHeartRateTutorial: () -> Unit,
    showSetScreenTutorial: Boolean,
    onDismissSetScreenTutorial: () -> Unit,
    showRestScreenTutorial: Boolean,
    onDismissRestScreenTutorial: () -> Unit,
){
    var showWorkoutInProgressDialog by remember { mutableStateOf(false) }

    val context = LocalContext.current
    val resources = LocalResources.current
    val screenState by viewModel.screenState.collectAsState()
    val workoutState = screenState.workoutState
    val cueExecution = (workoutState as? WorkoutState.Set)?.let { Triple(it.exerciseId, it.set.id, it.startTime) }
    LaunchedEffect(viewModel) {
        RunningTrackingService.state.collect { run ->
            if (run.running && !run.paused && run.setId != null) {
                viewModel.updateRunningCues(run.setId, run.startedAtRealtime, run.elapsedTimeMillis)
            }
        }
    }
    val timedCueEvent by viewModel.timedCueEvent.collectAsState()
    var displayedTimedCue by remember(cueExecution) { mutableStateOf<com.gabstra.myworkoutassistant.shared.workout.TimedExerciseCueEvent?>(null) }
    LaunchedEffect(timedCueEvent?.id) {
        timedCueEvent?.let { event ->
            viewModel.consumeTimedCue(event.id)?.let { text ->
                hapticsViewModel.doHardVibration()
                viewModel.lightScreenUp()
                displayedTimedCue = event.copy(text = text)
            }
        }
    }
    LaunchedEffect(displayedTimedCue?.id) {
        if (displayedTimedCue != null) {
            kotlinx.coroutines.delay(WorkoutCueDurationMillis)
            displayedTimedCue = null
        }
    }
    val scope = rememberWearCoroutineScope()

    // Superset cap/cadence cues are raised by the shared view model; haptics live in a
    // UI-scoped view model, so the hook is wired here.
    SideEffect {
        viewModel.setSupersetCueHook { hapticsViewModel.doHardVibrationTwiceWithBeep() }
    }
    DisposableEffect(Unit) {
        onDispose { viewModel.setSupersetCueHook(null) }
    }
    var hrBadgeHeight by remember { mutableStateOf(0.dp) }
    val badgeDensity = LocalDensity.current
    var hrStatus by remember(workoutState) { mutableStateOf<HeartRateStatus?>(null) }
    val selectedWorkout = screenState.selectedWorkout
    val sessionPhase = screenState.sessionPhase
    // Load once per workout, not on each set or swipe. Use one completed history
    // rather than combining the most recent performance of each exercise.
    val previousSession by produceState<CompletedReview?>(null, viewModel, selectedWorkout.globalId) {
        value = null
        val session = viewModel.loadLastCompletedSessionSnapshot(selectedWorkout.globalId) ?: return@produceState
        val recorded = viewModel.workoutStore.workouts.firstOrNull { it.id == session.history.workoutId }
        val exercises = session.setHistories.mapNotNull { it.exerciseId }.distinct().mapNotNull { id ->
            recorded?.findExercisePrescription(id) ?: selectedWorkout.findExercisePrescription(id)
        }.associateBy { it.id }
        if (exercises.isNotEmpty()) {
            value = CompletedReview(session.setHistories, session.restHistories, saving = false, recordedExercises = exercises)
        }
    }
    val cyclingSource = remember(context, viewModel) {
        com.gabstra.myworkoutassistant.shared.cycling.BleCyclingPowerSource(context, viewModel::registerCyclingPower)
    }
    val cyclingReading by cyclingSource.reading.collectAsState()
    val cyclingDisplay by viewModel.cyclingPowerDisplay.collectAsState()
    var cyclingDisplayMode by remember(selectedWorkout.id, viewModel.workoutStore.cyclingPowerDisplayMode) {
        mutableStateOf(viewModel.workoutStore.cyclingPowerDisplayMode)
    }
    val cyclingStatus by cyclingSource.status.collectAsState()
    val configuredPowerName = viewModel.workoutStore.cyclingPowerDeviceName
    val cyclingName = configuredPowerName?.trim()?.takeIf { it.isNotEmpty() }
    var cyclingDevice by remember(selectedWorkout.id, configuredPowerName) {
        mutableStateOf(com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerPreferences.deviceForProfile(context, configuredPowerName))
    }
    val cyclingActive = selectedWorkout.cyclingPowerEnabled && sessionPhase != WorkoutSessionPhase.COMPLETED
    val hasCyclingTarget = cyclingDevice != null || cyclingName != null
    val powerSet = workoutState as? WorkoutState.Set
    val currentExercise = powerSet?.let { viewModel.exercisesById[it.exerciseId] }
    val ftpWatts by produceState<Int?>(null, selectedWorkout.id, cyclingActive, hasCyclingTarget) {
        value = if (cyclingActive && hasCyclingTarget) viewModel.effectiveCyclingFtpWatts() else null
    }
    val supportsPower = currentExercise?.hasPowerIndicator(cyclingActive, hasCyclingTarget, ftpWatts) == true
    val powerTarget = currentExercise?.resolvedPowerTarget(ftpWatts)
    var preferPower by remember(currentExercise?.id, supportsPower) { mutableStateOf(supportsPower) }
    var showPercent by remember(selectedWorkout.id) { mutableStateOf(true) }
    val showPower = supportsPower && preferPower
    val displayWatts = if (cyclingReading == null || cyclingStatus != CyclingPowerStatus.STREAMING) null
        else when (cyclingDisplayMode) {
            CyclingPowerDisplayMode.INSTANTANEOUS -> cyclingReading?.measurement?.watts
            CyclingPowerDisplayMode.THREE_SECOND -> cyclingDisplay.threeSecondWatts
            CyclingPowerDisplayMode.EXERCISE_AVERAGE -> powerSet?.let { cyclingDisplay.exerciseAverages[it.exerciseId] }
        }
    val targetAlert = key(powerSet?.set?.id, cyclingDisplayMode) {
        workoutTargetAlert(hrStatus, showPower, displayWatts, powerTarget)
    }
    var showCyclingPicker by remember(selectedWorkout.id, cyclingActive, hasCyclingTarget) {
        mutableStateOf(cyclingActive && !hasCyclingTarget)
    }
    fun connectCyclingTarget() {
        val device = cyclingDevice
        if (device != null) cyclingSource.connect(device.address, cyclingName)
        else if (cyclingName != null) cyclingSource.connectByName(cyclingName)
    }
    if (showCyclingPicker && cyclingActive) {
        CyclingPowerPicker(
            source = cyclingSource,
            onSelect = { device ->
                com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerPreferences.select(context, device, configuredPowerName)
                cyclingDevice = device
                showCyclingPicker = false
            },
            onDismiss = {
                showCyclingPicker = false
            },
        )
    }
    // Once power setup finishes, a radio drop must not restart heart-rate preparation.
    var powerPreparationDone by remember(selectedWorkout.id, cyclingActive) { mutableStateOf(false) }
    LaunchedEffect(cyclingActive, cyclingStatus) {
        if (cyclingActive && cyclingStatus == CyclingPowerStatus.STREAMING) {
            powerPreparationDone = true
        }
    }
    val powerPreparationPending = cyclingActive && !powerPreparationDone &&
        (showCyclingPicker || hasCyclingTarget)
    val cyclingBattery by cyclingSource.batteryPercent.collectAsState()
    val cyclingLabel = cyclingDevice?.name ?: cyclingName
    val connectedPowerMeter = if (cyclingActive && cyclingLabel != null &&
        (cyclingStatus == CyclingPowerStatus.STREAMING || cyclingStatus == CyclingPowerStatus.SUBSCRIBED)
    ) listOf(ConnectedSensor(cyclingLabel, cyclingBattery)) else emptyList()
    var cyclingPermissionDenied by remember(selectedWorkout.id) { mutableStateOf(false) }
    val cyclingPermission = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) {
        cyclingPermissionDenied = com.gabstra.myworkoutassistant.shared.cycling.BleCyclingPowerSource
            .missingPermissions(context).isNotEmpty()
        if (cyclingActive && hasCyclingTarget && !cyclingPermissionDenied) {
            connectCyclingTarget()
        }
    }
    DisposableEffect(cyclingSource, cyclingActive, cyclingDevice, cyclingName, showCyclingPicker) {
        if (cyclingActive && !showCyclingPicker && hasCyclingTarget) {
            val missing = com.gabstra.myworkoutassistant.shared.cycling.BleCyclingPowerSource.missingPermissions(context)
            if (missing.isEmpty()) connectCyclingTarget() else cyclingPermission.launch(missing.toTypedArray())
        }
        onDispose { cyclingSource.close() }
    }
    val userAge = screenState.userAge
    val measuredMaxHeartRate = screenState.measuredMaxHeartRate
    val restingHeartRate = screenState.restingHeartRate
    // Every enabled external source connects at once; the watch sensor runs alongside them.
    val enabledExternalHeartRateControllers: List<ExternalHeartRateDeviceController> =
        selectedWorkout.enabledHeartRateSources.mapNotNull { source ->
            when (source) {
                HeartRateSource.POLAR_BLE -> polarViewModel
                HeartRateSource.WHOOP_BLE -> whoopHeartRateViewModel
                HeartRateSource.WATCH_SENSOR -> null
            }
        }
    // Session-owned collectors stay active across set, rest and calibration screens.
    LaunchedEffect(sessionPhase, selectedWorkout.enabledHeartRateSources) {
        if (sessionPhase != WorkoutSessionPhase.ACTIVE) return@LaunchedEffect
        if (HeartRateSource.WATCH_SENSOR in selectedWorkout.enabledHeartRateSources) {
            launch {
                hrViewModel.heartRateSamples.collect { sample ->
                    viewModel.registerHeartBeat(sample.bpm, source = HeartRateSource.WATCH_SENSOR)
                }
            }
        }
        enabledExternalHeartRateControllers.forEach { controller ->
            launch { controller.connectionState.collect { viewModel.setHrSourceAvailable(controller.source, it.isReady) } }
            launch { controller.samples.collect { sample ->
                viewModel.registerHeartBeat(sample.bpm, sample.rrMs, source = controller.source)
            } }
        }
    }
    val externalInitializedFlags = enabledExternalHeartRateControllers.map {
        it.hasBeenInitialized.collectAsState()
    }
    val externalSkippedFlags = enabledExternalHeartRateControllers.map {
        it.isSkippedForSession.collectAsState()
    }
    val shouldReconnectExternals = enabledExternalHeartRateControllers.indices.any { index ->
        externalInitializedFlags[index].value && !externalSkippedFlags[index].value
    }
    val isRefreshing = screenState.isRefreshing
    val reloadingMessage = stringResource(R.string.wear_reloading_workout)
    val resumingMessage = stringResource(R.string.wear_resuming_workout)
    val renderModel = remember(sessionPhase, isRefreshing, reloadingMessage, resumingMessage, powerPreparationPending) {
        resolveWorkoutPhaseRenderModel(
            sessionPhase = sessionPhase,
            isRefreshing = isRefreshing,
            reloadingMessage = reloadingMessage,
            resumingMessage = resumingMessage,
            powerPreparationPending = powerPreparationPending,
        )
    }
    val onBeforeGoHome = remember(selectedWorkout) {
        {
            // Ensure no timer background loop remains active after leaving workout flow.
                viewModel.workoutTimerService.unregisterAll()
            try {
                hrViewModel.stopMeasuringHeartRate()
                enabledExternalHeartRateControllers.forEach { it.disconnectFromDevice() }
                scope.launch {
                    viewModel.stopMotionCaptureForExit()
                }
            } catch (exception: Exception) {
                android.util.Log.e("WorkoutScreen", "Error stopping sensors on Go Home", exception)
            }
            Unit
        }
    }

    DisposableEffect(Unit) {
        onDispose {
            // Defensive cleanup for any navigation path that leaves WorkoutScreen.
            viewModel.workoutTimerService.unregisterAll()
        }
    }

    val topOverlayController = rememberTopOverlayController()
    WorkoutTimerEffects(viewModel, screenState)

    @Composable
    fun heartRateChartComposable(
        modifier: Modifier = Modifier,
        lowerBoundMaxHRPercent: Float? = null,
        upperBoundMaxHRPercent: Float? = null
    ){
        HeartRateLive(
            modifier = modifier,
            appViewModel = viewModel,
            hapticsViewModel = hapticsViewModel,
            hrViewModel = hrViewModel,
            externalHeartRateControllers = enabledExternalHeartRateControllers,
            includeWatchSensor =
                HeartRateSource.WATCH_SENSOR in selectedWorkout.enabledHeartRateSources,
            userAge = userAge,
            measuredMaxHeartRate = measuredMaxHeartRate,
            restingHeartRate = restingHeartRate,
            lowerBoundMaxHRPercent = lowerBoundMaxHRPercent,
            upperBoundMaxHRPercent = upperBoundMaxHRPercent,
            visible = !showPower,
            onCycleToPower = if (supportsPower) ({ preferPower = true }) else null,
            onHrStatusChange = { status -> hrStatus = status }
        )
    }

    CustomDialogYesOnLongPress(
        show = showWorkoutInProgressDialog,
        title = stringResource(R.string.wear_workout_in_progress_dialog),
        handleYesClick = {
            hapticsViewModel.doGentleVibration()

            //viewModel.pushAndStoreWorkoutData(false,context)
            try {
                hrViewModel.stopMeasuringHeartRate()
                enabledExternalHeartRateControllers.forEach { it.disconnectFromDevice() }
            } catch (exception: Exception) {
                android.util.Log.e("WorkoutScreen", "Error stopping sensors on workout end", exception)
            }
            cancelWorkoutInProgressNotification(context)
            // Flush any pending sync before navigating away
            scope.launch {
                viewModel.flushWorkoutSync()
            }
            navController.navigate(Screen.WorkoutSelection.route){
                popUpTo(0) {
                    inclusive = true
                }
            }
        },
        handleNoClick = {
            hapticsViewModel.doGentleVibration()
            showWorkoutInProgressDialog = false
            viewModel.resumeWorkout()
        },
        closeTimerInMillis = 5000,
        handleOnAutomaticClose = {
            showWorkoutInProgressDialog = false
            viewModel.resumeWorkout()
        },
        onVisibilityChange = { isVisible ->
            if (isVisible) {
                viewModel.setDimming(false)
            } else {
                viewModel.reEvaluateDimmingForCurrentState()
            }
        }
    )

    val isCustomDialogOpen = screenState.isCustomDialogOpen

    CustomBackHandler(
        onPress = {

        },
        onSinglePress = {
            if(showWorkoutInProgressDialog) return@CustomBackHandler
            if (sessionPhase != WorkoutSessionPhase.ACTIVE &&
                sessionPhase != WorkoutSessionPhase.COMPLETED
            ) {
                return@CustomBackHandler
            }
            
            when (workoutState) {
                is WorkoutState.Set -> {
                    val isActiveRun = viewModel.exercisesById[workoutState.exerciseId]?.exerciseType == ExerciseType.RUNNING &&
                        RunningTrackingService.state.value.running
                    if (isActiveRun) {
                        viewModel.openRunningControlsDialog()
                    } else if (
                        workoutState.set is TimedDurationSet || workoutState.set is EnduranceSet
                    ) {
                        if (viewModel.workoutTimerService.isTimerRegistered(workoutState.set.id)) {
                            viewModel.openSetStopControlsDialog()
                        } else {
                            viewModel.openCustomDialog()
                        }
                    } else {
                        viewModel.openCustomDialog()
                    }
                    viewModel.lightScreenUp()
                }
                is WorkoutState.Rest -> {
                    viewModel.openCustomDialog()
                    viewModel.lightScreenUp()
                }
                is WorkoutState.CalibrationLoadSelection -> {
                    Toast.makeText(context, resources.getString(R.string.wear_double_press_confirm_weight), Toast.LENGTH_SHORT).show()
                }
                is WorkoutState.CalibrationRIRSelection -> {
                    Toast.makeText(context, resources.getString(R.string.wear_double_press_confirm_rir), Toast.LENGTH_SHORT).show()
                }
                is WorkoutState.AutoRegulationRIRSelection -> {
                    Toast.makeText(context, resources.getString(R.string.wear_double_press_confirm_rir), Toast.LENGTH_SHORT).show()
                }
                else -> {
                    // Keep existing behavior for other states
                    viewModel.openCustomDialog()
                    viewModel.lightScreenUp()
                }
            }
        },
        onDoublePress = {
            android.util.Log.d("WorkoutSync", "Double-press back button detected, workoutState: $workoutState")
            if (sessionPhase != WorkoutSessionPhase.ACTIVE &&
                sessionPhase != WorkoutSessionPhase.COMPLETED
            ) {
                return@CustomBackHandler
            }
            if(workoutState is WorkoutState.Completed || isCustomDialogOpen) return@CustomBackHandler
            
            when (workoutState) {
                is WorkoutState.Set -> {
                    // Set completion now handled by single-press dialog in ExerciseScreen
                    // No-op for double-press
                }
                is WorkoutState.CalibrationLoadSelection -> {
                    // CalibrationLoadSelectionScreen handles its own back button logic
                    // This case should not be reached, but handle it gracefully
                }
                is WorkoutState.CalibrationRIRSelection -> {
                    // CalibrationRIRScreen handles its own back button logic
                }
                is WorkoutState.AutoRegulationRIRSelection -> {
                    // AutoRegulationRIRScreen handles its own back button logic
                }
                is WorkoutState.Rest -> {
                    // Rest skip now handled by single-press dialog in RestScreen
                    // No-op for double-press
                }
                else -> {
                    // Keep existing behavior for other states (pause workout)
                    showWorkoutInProgressDialog = true
                    viewModel.pauseWorkout()
                    viewModel.lightScreenUp()
                }
            }
        }
    )

    // Both sources run at once: the strap is the HR of record, the watch keeps measuring its own
    // HR (recorded alongside for comparison) plus what only it can (sweat loss, skin temperature).
    LaunchedEffect(selectedWorkout.usesExternalHeartRateDevice) {
        // The of-record source follows the workout config until the user switches it live.
        viewModel.setActiveHrSource(
            if (selectedWorkout.usesExternalHeartRateDevice) {
                selectedWorkout.heartRateSource
            } else {
                HeartRateSource.WATCH_SENSOR
            }
        )
        hrViewModel.startMeasuringHeartRate()
    }
    DisposableEffect(selectedWorkout.usesExternalHeartRateDevice) {
        onDispose { hrViewModel.stopMeasuringHeartRate() }
    }

    LifecycleObserver(
        onPaused = {
            try {
                viewModel.workoutTimerService.pauseForBackground()
                hrViewModel.stopMeasuringHeartRate()
                // Flush timer state to database before app pauses/closes
                // This ensures timer progress is persisted even if app is killed
                scope.launch {
                    try {
                        viewModel.flushTimerState()
                        viewModel.pauseMotionCaptureForBackground()
                        // Persist a fresh recovery snapshot after timer flush so process-death
                        // recovery uses the exact paused timer value.
                        viewModel.persistRecoverySnapshotNow(synchronous = true)
                    } catch (exception: Exception) {
                        android.util.Log.e("WorkoutScreen", "Error flushing timer state", exception)
                    }
                }
            } catch (exception: Exception) {
                android.util.Log.e("WorkoutScreen", "Error stopping heart rate measurement", exception)
            }
        },
        onResumed = {
            try {
                viewModel.workoutTimerService.resumeFromBackground()
                hrViewModel.startMeasuringHeartRate()
                if (shouldReconnectExternals) {
                    enabledExternalHeartRateControllers.indices.forEach { index ->
                        if (externalInitializedFlags[index].value &&
                            !externalSkippedFlags[index].value
                        ) {
                            enabledExternalHeartRateControllers[index].foregroundEntered()
                            enabledExternalHeartRateControllers[index].connectToDevice()
                        }
                    }
                }
            } catch (exception: Exception) {
                android.util.Log.e("WorkoutScreen", "Error resuming heart-rate source", exception)
            }
        }
    )

    // Ambient mode is intentionally disabled while KeepOn owns the active workout screen.
    CompositionLocalProvider(LocalTopOverlayController provides topOverlayController) {
            LaunchedEffect(showHeartRateTutorial) {
                if (showHeartRateTutorial) {
                    viewModel.setDimming(false)
                    topOverlayController.show(owner = "workout_heart_rate_tutorial") {
                        TutorialOverlay(
                            visible = true,
                            steps = listOf(
                                TutorialStep(stringResource(R.string.wear_tutorial_heart_rate_title), stringResource(R.string.wear_tutorial_heart_rate_desc)),
                                TutorialStep(stringResource(R.string.wear_tutorial_workout_progress_title), stringResource(R.string.wear_tutorial_workout_progress_desc)),
                                TutorialStep(stringResource(R.string.wear_tutorial_complete_set_title), stringResource(R.string.wear_tutorial_complete_set_hint))
                            ),
                            onDismiss = onDismissHeartRateTutorial,
                            hapticsViewModel = hapticsViewModel
                        )
                    }
                } else {
                    topOverlayController.clear("workout_heart_rate_tutorial")
                    viewModel.reEvaluateDimmingForCurrentState()
                }
            }

            Box(
                modifier = Modifier
                    .fillMaxSize(),
            ) {
            if (renderModel.loadingMessage != null) {
                LoadingScreen(viewModel, renderModel.loadingMessage)
                return@Box
            }

            val stateTypeKey = remember(workoutState) {
                when (workoutState) {
                    is WorkoutState.Preparing -> "Preparing"
                    is WorkoutState.Set -> "Set"
                    is WorkoutState.Rest -> "Rest"
                    is WorkoutState.Completed -> "Completed"
                    is WorkoutState.CalibrationLoadSelection -> "Calibration Load Selection"
                    is WorkoutState.CalibrationRIRSelection -> "Calibration RIR Selection"
                    is WorkoutState.AutoRegulationRIRSelection -> "Auto-regulation RIR"
                }
            }

            key(stateTypeKey) {
                Box(modifier = Modifier.fillMaxSize()) {
                    if (renderModel.showHeader) {
                        Box(
                            modifier = Modifier
                                .align(Alignment.TopCenter)
                                .fillMaxWidth()
                                .height(WorkoutPagerLayoutTokens.WorkoutHeaderTopPadding+WorkoutPagerLayoutTokens.WorkoutHeaderHeight)
                                .background(MaterialTheme.colorScheme.background)
                                .zIndex(1f),
                            contentAlignment = Alignment.Center
                        ) {
                            WorkoutStateHeader(
                                modifier = Modifier.padding(top = WorkoutPagerLayoutTokens.WorkoutHeaderTopPadding + 2.5.dp),
                                workoutState = workoutState,
                                viewModel = viewModel,
                                hapticsViewModel = hapticsViewModel
                            )
                        }
                    }

                    Box(
                        modifier = Modifier.fillMaxSize()
                    ) {
                        if (renderModel.preparationStep == WorkoutPreparationStep.POWER) {
                            if (!showCyclingPicker) {
                                CyclingPowerConnectingDialog(
                                    status = if (cyclingPermissionDenied) {
                                        CyclingPowerStatus.PERMISSION_REQUIRED
                                    } else cyclingStatus,
                                    onDismiss = { powerPreparationDone = true },
                                    onBack = {
                                        navController.navigate(Screen.WorkoutSelection.route) {
                                            popUpTo(0) { inclusive = true }
                                        }
                                    },
                                )
                            }
                        } else if (renderModel.preparationStep == WorkoutPreparationStep.HEART_RATE) {
                            val preparingState = workoutState as? WorkoutState.Preparing
                                ?: WorkoutState.Preparing(dataLoaded = false)
                            if(!selectedWorkout.usesExternalHeartRateDevice) {
                                PreparingStandardScreen(
                                    viewModel,
                                    hapticsViewModel,
                                    hrViewModel,
                                    preparingState,
                                    otherSensors = connectedPowerMeter,
                                )
                            } else if (enabledExternalHeartRateControllers.isNotEmpty()) {
                                PreparingExternalHeartRateScreen(
                                    viewModel,
                                    hapticsViewModel,
                                    navController,
                                    enabledExternalHeartRateControllers,
                                    hrViewModel,
                                    preparingState,
                                    otherSensors = connectedPowerMeter,
                                )
                            }
                        } else if (renderModel.renderCompletedContent) {
                            WorkoutCompleteScreen(
                                navController,
                                viewModel,
                                workoutState as WorkoutState.Completed,
                                hrViewModel,
                                hapticsViewModel,
                                enabledExternalHeartRateControllers
                            )
                        } else if (renderModel.renderActiveContent) {
                            when(workoutState){
                                is WorkoutState.Preparing -> Unit
                                is WorkoutState.CalibrationLoadSelection -> {
                                CalibrationLoadScreen(
                                    viewModel = viewModel,
                                    hapticsViewModel = hapticsViewModel,
                                    state = workoutState,
                                    navController = navController,
                                    onBeforeGoHome = onBeforeGoHome,
                                    hearthRateChart = { modifier ->
                                        heartRateChartComposable(
                                            modifier = modifier,
                                            lowerBoundMaxHRPercent = workoutState.lowerBoundMaxHRPercent,
                                            upperBoundMaxHRPercent = workoutState.upperBoundMaxHRPercent
                                        )
                                    },
                                    onWeightSelected = { selectedWeight ->
                                        // Update set data with selected weight
                                        val newSetData = when (val currentData =
                                            workoutState.currentSetData) {
                                            is WeightSetData -> currentData.copy(actualWeight = selectedWeight)
                                            is BodyWeightSetData -> currentData.copy(additionalWeight = selectedWeight)
                                            else -> currentData
                                        }
                                        val updatedSetData = when (newSetData) {
                                            is WeightSetData -> newSetData.copy(volume = newSetData.calculateVolume())
                                            is BodyWeightSetData -> newSetData.copy(volume = newSetData.calculateVolume())
                                            else -> newSetData
                                        }
                                        workoutState.currentSetData = updatedSetData
                                        // Move directly to set execution (or warmups if enabled)
                                        viewModel.confirmCalibrationLoad()
                                    }
                                )
                            }
                                is WorkoutState.CalibrationRIRSelection -> {
                                CalibrationRIRScreen(
                                    viewModel = viewModel,
                                    hapticsViewModel = hapticsViewModel,
                                    state = workoutState,
                                    navController = navController,
                                    onBeforeGoHome = onBeforeGoHome,
                                    hearthRateChart = { modifier ->
                                        heartRateChartComposable(
                                            modifier = modifier,
                                            lowerBoundMaxHRPercent = workoutState.lowerBoundMaxHRPercent,
                                            upperBoundMaxHRPercent = workoutState.upperBoundMaxHRPercent
                                        )
                                    },
                                    onRIRConfirmed = { rir, formBreaks ->
                                        viewModel.applyCalibrationRIR(rir, formBreaks)
                                    }
                                )
                            }
                                is WorkoutState.AutoRegulationRIRSelection -> {
                                AutoRegulationRIRScreen(
                                    viewModel = viewModel,
                                    hapticsViewModel = hapticsViewModel,
                                    state = workoutState,
                                    navController = navController,
                                    onBeforeGoHome = onBeforeGoHome,
                                    hearthRateChart = { modifier ->
                                        heartRateChartComposable(
                                            modifier = modifier,
                                            lowerBoundMaxHRPercent = workoutState.lowerBoundMaxHRPercent,
                                            upperBoundMaxHRPercent = workoutState.upperBoundMaxHRPercent
                                        )
                                    },
                                )
                            }
                                is WorkoutState.Set -> {
                                LaunchedEffect(showSetScreenTutorial) {
                                    if (showSetScreenTutorial) {
                                        viewModel.setDimming(false)
                                        topOverlayController.show(owner = "workout_set_tutorial") {
                                            TutorialOverlay(
                                                visible = true,
                                                steps = listOf(
                                                    TutorialStep(stringResource(R.string.wear_tutorial_edit_set_title), stringResource(R.string.wear_tutorial_edit_set_desc)),
                                                    TutorialStep(stringResource(R.string.wear_tutorial_more_views_title), stringResource(R.string.wear_tutorial_more_views_desc)),
                                                    TutorialStep(stringResource(R.string.wear_tutorial_restore_title), stringResource(R.string.wear_tutorial_restore_desc)),
                                                    TutorialStep(stringResource(R.string.wear_tutorial_save_set_title), stringResource(R.string.wear_tutorial_complete_set_hint))
                                                ),
                                                onDismiss = onDismissSetScreenTutorial,
                                                hapticsViewModel = hapticsViewModel
                                            )
                                        }
                                    } else {
                                        topOverlayController.clear("workout_set_tutorial")
                                        viewModel.reEvaluateDimmingForCurrentState()
                                    }
                                }

                                DisposableEffect(Unit) {
                                    onDispose {
                                        topOverlayController.clear("workout_set_tutorial")
                                    }
                                }

                                if (!showSetScreenTutorial) {
                                    key(workoutState.exerciseId) {
                                        ExerciseScreen(
                                            hrBadgeHeight = if (targetAlert.status == null) 0.dp else hrBadgeHeight,
                                            previousSession = previousSession,
                                            viewModel = viewModel,
                                            hapticsViewModel = hapticsViewModel,
                                            state = workoutState,
                                            hearthRateChart = { modifier ->
                                                heartRateChartComposable(
                                                    modifier = modifier,
                                                    lowerBoundMaxHRPercent = workoutState.lowerBoundMaxHRPercent,
                                                    upperBoundMaxHRPercent = workoutState.upperBoundMaxHRPercent
                                                )
                                                if (showPower) CyclingFtpIndicator(
                                                    modifier = modifier,
                                                    watts = displayWatts,
                                                    ftpWatts = ftpWatts,
                                                    target = powerTarget,
                                                    showPercent = showPercent,
                                                    onToggleUnits = {
                                                        showPercent = !showPercent
                                                        hapticsViewModel.doGentleVibration()
                                                    },
                                                    onShowHeartRate = {
                                                        preferPower = false
                                                        hapticsViewModel.doGentleVibration()
                                                    },
                                                )
                                            },
                                            navController = navController,
                                            onBeforeGoHome = onBeforeGoHome,
                                            timedCue = displayedTimedCue?.text,
                                            powerPage = if (cyclingActive) ({
                                                val power = cyclingReading
                                                WorkoutCyclingPowerPage(
                                                    watts = if (power == null) null else displayWatts,
                                                    hasReading = power != null,
                                                    displayLabel = stringResource(when (cyclingDisplayMode) {
                                                        CyclingPowerDisplayMode.THREE_SECOND -> R.string.wear_power_display_three_second
                                                        CyclingPowerDisplayMode.INSTANTANEOUS -> R.string.wear_power_display_instant
                                                        CyclingPowerDisplayMode.EXERCISE_AVERAGE -> R.string.wear_power_display_exercise
                                                    }),
                                                    onChangeDisplayMode = {
                                                        val modes = CyclingPowerDisplayMode.entries
                                                        cyclingDisplayMode = modes[(cyclingDisplayMode.ordinal + 1) % modes.size]
                                                        hapticsViewModel.doGentleVibration()
                                                    },
                                                    cadence = power?.cadenceRpm?.toInt()?.toString() ?: "—",
                                                    left = power?.measurement?.leftBalancePercent?.toInt()?.toString() ?: "—",
                                                    right = power?.measurement?.leftBalancePercent?.toInt()?.let { (100 - it).toString() } ?: "—",
                                                    statusText = stringResource(cyclingStatus.compactLabelRes()),
                                                    sensorDisconnected = cyclingStatus !in setOf(
                                                        CyclingPowerStatus.SUBSCRIBED,
                                                        CyclingPowerStatus.STREAMING,
                                                    ),
                                                    targetText = powerTarget?.let { stringResource(R.string.wear_power_target_range, it.minimumWatts, it.maximumWatts) },
                                                    retryEnabled = power == null,
                                                    onRetry = {
                                                        val device = cyclingDevice
                                                        if ((device == null && cyclingName == null) || cyclingStatus == CyclingPowerStatus.AMBIGUOUS ||
                                                            cyclingStatus == CyclingPowerStatus.RETRYING ||
                                                            cyclingStatus == CyclingPowerStatus.FAILED ||
                                                            cyclingStatus == CyclingPowerStatus.UNSUPPORTED) {
                                                            cyclingSource.close()
                                                            showCyclingPicker = true
                                                        } else {
                                                            val missing = com.gabstra.myworkoutassistant.shared.cycling.BleCyclingPowerSource.missingPermissions(context)
                                                            if (missing.isEmpty()) connectCyclingTarget() else cyclingPermission.launch(missing.toTypedArray())
                                                        }
                                                    },
                                                )
                                            }) else null,
                                        )
                                    }
                                }
                            }
                                is WorkoutState.Rest -> {
                                LaunchedEffect(showRestScreenTutorial, workoutState.set.id) {
                                    if (showRestScreenTutorial) {
                                        viewModel.setDimming(false)
                                        topOverlayController.show(owner = "workout_rest_tutorial") {
                                            TutorialOverlay(
                                                visible = true,
                                                steps = listOf(
                                                    TutorialStep(stringResource(R.string.wear_tutorial_rest_timer_title), stringResource(R.string.wear_tutorial_rest_timer_desc)),
                                                    TutorialStep(stringResource(R.string.wear_tutorial_preview_exercises_title), stringResource(R.string.wear_tutorial_preview_exercises_desc)),
                                                    TutorialStep(stringResource(R.string.wear_tutorial_wake_up_title), stringResource(R.string.wear_tutorial_wake_up_desc)),
                                                    TutorialStep(stringResource(R.string.wear_tutorial_skip_early_title), stringResource(R.string.wear_tutorial_skip_early_desc))
                                                ),
                                                onDismiss = onDismissRestScreenTutorial,
                                                hapticsViewModel = hapticsViewModel
                                            )
                                        }
                                    } else {
                                        topOverlayController.clear("workout_rest_tutorial")
                                        viewModel.reEvaluateDimmingForCurrentState()
                                    }
                                }

                                RestScreen(
                                    previousSession = previousSession,
                                    viewModel = viewModel,
                                    hapticsViewModel = hapticsViewModel,
                                    state = workoutState,
                                    hearthRateChart = { modifier ->
                                        heartRateChartComposable(modifier = modifier)
                                    },
                                    onBeforeGoHome = onBeforeGoHome,
                                    onTimerEnd = {
                                        try {
                                            // Rotating EMOM hold rest: the cadence boundary advances.
                                            if (workoutState.isCadenceHold) return@RestScreen
                                            if (!MyApplication.isAppInForeground()) {
                                                showTimerCompletedNotification(
                                                    context = context,
                                                    workoutGlobalId = selectedWorkout.globalId,
                                                    title = resources.getString(R.string.notif_rest_finished),
                                                    message = resources.getString(R.string.notif_time_for_next_set)
                                                )
                                            }
                                            viewModel.storeSetData()
                                            val isDone = viewModel.isNextStateCompleted()
                                            if (isDone) {
                                                // Advance immediately; the completion screen
                                                // gates its exit on the single shared push.
                                                viewModel.pushAndStoreWorkoutData(isDone = true, context = context)
                                                viewModel.goToNextState()
                                                viewModel.lightScreenUp()
                                            } else {
                                                viewModel.pushAndStoreWorkoutData(isDone = false, context = context) {
                                                    try {
                                                        viewModel.goToNextState()
                                                        viewModel.lightScreenUp()
                                                    } catch (exception: Exception) {
                                                        android.util.Log.e("WorkoutScreen", "Error in onTimerEnd callback", exception)
                                                    }
                                                }
                                            }
                                        } catch (exception: Exception) {
                                            android.util.Log.e("WorkoutScreen", "Error handling timer end", exception)
                                        }
                                    },
                                    navController = navController,
                                )
                            }
                                is WorkoutState.Completed -> Unit
                            }
                        }
                    }
                }
            }
            // Sync status badge (non-blocking)

            // HR target indicators (non-blocking)
            HrStatusBadge(
                hrStatus = targetAlert.status,
                messageOverride = targetAlert.message,
                modifier = Modifier.onSizeChanged { hrBadgeHeight = with(badgeDensity) { it.height.toDp() } },
            )

            TopOverlayHost(controller = topOverlayController)

            // AmbientWorkoutOverlay remains below for future re-enablement, but is not rendered.
        }
    }
}

@Composable
private fun AmbientWorkoutOverlay(
    ambientState: AmbientState,
    screenState: WorkoutScreenState,
    viewModel: AppViewModel
) {
    val workoutState = screenState.workoutState
    val context = LocalContext.current
    val resources = LocalResources.current
    val configuration = LocalConfiguration.current
    val exerciseName = remember(workoutState, viewModel.exercisesById) {
        val exerciseId = when (workoutState) {
            is WorkoutState.Set -> workoutState.exerciseId
            is WorkoutState.Rest -> workoutState.exerciseId
            is WorkoutState.CalibrationLoadSelection -> workoutState.exerciseId
            is WorkoutState.CalibrationRIRSelection -> workoutState.exerciseId
            is WorkoutState.AutoRegulationRIRSelection -> workoutState.exerciseId
            else -> null
        }
        exerciseId?.let { viewModel.exercisesById[it]?.name }
    }
    val phaseText = remember(workoutState, context, configuration) { ambientPhaseText(context, workoutState) }
    val detailText = remember(workoutState, context, configuration) { ambientDetailText(context, workoutState) }
    val progressText = remember(workoutState, viewModel.allWorkoutStates.size) {
        val stateIndex = viewModel.allWorkoutStates.indexOfFirst { it === workoutState }
        if (stateIndex >= 0 && viewModel.allWorkoutStates.isNotEmpty()) {
            "${stateIndex + 1}/${viewModel.allWorkoutStates.size}"
        } else {
            null
        }
    }
    val setCounterText = remember(workoutState, configuration) {
        (workoutState as? WorkoutState.Set)
            ?.let { state ->
                viewModel.getSetCounterForExercise(state.exerciseId, state)
                    ?.let { (current, total) ->
                        if (total > 1) {
                            resources.getString(R.string.wear_set_counter_with_total, current, total)
                        } else {
                            resources.getString(R.string.wear_set_counter, current)
                        }
                    }
            }
    }
    val overlayModel = ambientOverlayModel(
        exercise = (workoutState as? WorkoutState.Set)?.let { viewModel.exercisesById[it.exerciseId] },
        context = context,
        workoutState = workoutState,
        exerciseName = exerciseName,
        metadataText = setCounterText ?: detailText ?: progressText,
        progressText = progressText,
        formatWeightForState = { weight, equipmentId ->
            equipmentId
                ?.let { viewModel.getEquipmentById(it) }
                ?.formatWeight(weight)
                ?: formatWeight(weight)
        }
    )
    val timeFormatter = remember { DateTimeFormatter.ofPattern("HH:mm") }

    AmbientWorkoutOverlayContent(
        ambientState = ambientState,
        model = overlayModel.copy(phaseText = phaseText),
        timeContent = {
            AmbientAwareTime(stateUpdate = ambientState) { dateTime, _ ->
                AmbientWorkoutTimeText(timeFormatter.format(dateTime))
            }
        }
    )
}

@Composable
private fun AmbientWorkoutOverlayContent(
    ambientState: AmbientState,
    model: AmbientWorkoutOverlayModel,
    timeContent: @Composable () -> Unit
) {
    val context = LocalContext.current
    val resources = LocalResources.current
    val offsetDp = (ambientState as? AmbientState.Ambient)
        ?.takeIf { it.burnInProtectionRequired }
        ?.let { (((it.updateTimeMillis / 60_000L) % 3L) - 1L).toInt().dp }
        ?: 0.dp

    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(Color.Black)
            .semantics {
                contentDescription = resources.getString(R.string.wear_ambient_overlay_cd)
            }
            .zIndex(20f),
        contentAlignment = Alignment.TopCenter
    ) {
        Column(
            modifier = Modifier
                .fillMaxSize()
                .offset(x = offsetDp, y = -offsetDp),
            verticalArrangement = Arrangement.Top,
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .height(AmbientTimeRowHeight)
                    .padding(horizontal = 24.dp),
                contentAlignment = Alignment.Center
            ) {
                timeContent()
            }

            AmbientWorkoutExerciseName(
                name = model.exerciseName.orEmpty(),
                modifier = Modifier.semantics(mergeDescendants = true) {
                    contentDescription = resources.getString(
                        R.string.wear_ambient_exercise_cd,
                        model.exerciseName.orEmpty(),
                    )
                },
            )
            Spacer(modifier = Modifier.height(2.5.dp))
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 32.dp)
                    .semantics {
                        contentDescription = resources.getString(
                            R.string.wear_ambient_phase_cd,
                            model.phaseText,
                        )
                    },
                horizontalArrangement = Arrangement.Center,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Text(
                    text = model.phaseText.uppercase(),
                    color = Color.White,
                    style = MaterialTheme.typography.bodyExtraSmall.copy(fontWeight = FontWeight.Medium),
                    maxLines = 1,
                    textAlign = TextAlign.Center,
                    overflow = TextOverflow.Ellipsis
                )

                if (!model.metadataText.isNullOrBlank()) {
                    Spacer(modifier = Modifier.width(5.dp))
                    Text(
                        text = model.metadataText,
                        color = Color.White,
                        style = MaterialTheme.typography.bodyExtraSmall.copy(fontWeight = FontWeight.Medium),
                        maxLines = 1,
                        textAlign = TextAlign.Center,
                        overflow = TextOverflow.Ellipsis
                    )
                }
            }

            Spacer(Modifier.size(15.dp))

            AmbientWorkoutMetricsRow(metrics = model.metrics)

            if (!model.progressText.isNullOrBlank()) {
                Spacer(Modifier.size(10.dp))
                TightNumericText(
                    text = "${model.progressText}",
                    color = Color.White,
                    style = MaterialTheme.typography.numeralMicro,
                    textAlign = TextAlign.Center
                )
            }
        }
    }
}

/**
 * The exercise name is the widest line in the ambient overlay. On a round display the
 * usable width at the name's vertical band is a chord of the viewport circle, not the
 * full 396 px panel width, so centering an unbounded single line leaves ink outside the
 * round boundary. Keep the name inside the chord and fade the clipped trailing edge.
 *
 * The band starts one dp below the [AmbientTimeRowHeight] time row because burn-in
 * protection can shift the whole column up by 1 dp; the extra [AmbientRoundSafetyInset]
 * absorbs that shift, rounding and glyph overhang. The layout is static: no marquee or
 * animation, which keeps ambient mode battery-friendly.
 */
@Composable
private fun AmbientWorkoutExerciseName(
    name: String,
    modifier: Modifier = Modifier,
) {
    val style = MaterialTheme.typography.titleMedium.copy(fontWeight = FontWeight.SemiBold)
    val density = LocalDensity.current
    val layoutDirection = LocalLayoutDirection.current
    val textMeasurer = rememberTextMeasurer()

    BoxWithConstraints(
        modifier = modifier.fillMaxWidth(),
        contentAlignment = Alignment.Center,
    ) {
        val safeWidth = ambientRoundSafeContentWidth(maxWidth)
        val safeWidthPx = with(density) { safeWidth.toPx() }
        val overflows = remember(name, style, safeWidthPx, density, layoutDirection) {
            if (safeWidthPx <= 0f) {
                false
            } else {
                textMeasurer.measure(
                    text = AnnotatedString(name),
                    style = style,
                    overflow = TextOverflow.Clip,
                    softWrap = false,
                    maxLines = 1,
                    layoutDirection = layoutDirection,
                    density = density,
                ).size.width > safeWidthPx
            }
        }

        if (!overflows) {
            Text(
                text = name,
                color = Color.White,
                style = style,
                maxLines = 1,
                textAlign = TextAlign.Center,
            )
        } else {
            Box(
                modifier = Modifier
                    .width(safeWidth)
                    .clipToBounds()
                    .drawWithContent {
                        drawContent()
                        val fadeWidthPx = AmbientNameEdgeFadeWidth.toPx().coerceAtMost(size.width / 2f)
                        val fadeStart = if (layoutDirection == LayoutDirection.Rtl) 0f else size.width - fadeWidthPx
                        val fadeBrush = if (layoutDirection == LayoutDirection.Rtl) {
                            Brush.horizontalGradient(
                                0f to Color.Black,
                                1f to Color.Transparent,
                                startX = fadeStart,
                                endX = fadeStart + fadeWidthPx,
                            )
                        } else {
                            Brush.horizontalGradient(
                                0f to Color.Transparent,
                                1f to Color.Black,
                                startX = fadeStart,
                                endX = fadeStart + fadeWidthPx,
                            )
                        }
                        drawRect(
                            brush = fadeBrush,
                            topLeft = Offset(fadeStart, 0f),
                            size = Size(fadeWidthPx, size.height),
                        )
                    },
            ) {
                Text(
                    text = name,
                    modifier = Modifier.fillMaxWidth(),
                    color = Color.White,
                    style = style,
                    maxLines = 1,
                    softWrap = false,
                    overflow = TextOverflow.Clip,
                    textAlign = TextAlign.Start,
                )
            }
        }
    }
}

private val AmbientTimeRowHeight: Dp = 28.dp
private val AmbientExerciseNameBandTop: Dp = AmbientTimeRowHeight + 1.dp
private val AmbientRoundSafetyInset: Dp = 3.dp
private val AmbientNameEdgeFadeWidth: Dp = 12.dp

/**
 * Width of the round display chord at [AmbientExerciseNameBandTop], minus a small margin so
 * the glyphs, the 1 dp burn-in shift and rounding all stay inside the circle. Falls back to
 * the viewport width when the viewport is too short for the band geometry.
 */
private fun ambientRoundSafeContentWidth(viewportWidth: Dp): Dp {
    val bandTop = AmbientExerciseNameBandTop.value
    val radius = viewportWidth.value / 2f
    if (radius <= bandTop) return viewportWidth
    val halfChord = sqrt((radius * radius - (radius - bandTop) * (radius - bandTop)).coerceAtLeast(0f))
    return (halfChord * 2f).dp - AmbientRoundSafetyInset * 2f
}

@Composable
private fun AmbientWorkoutMetricsRow(metrics: List<AmbientWorkoutMetric>) {
    val context = LocalContext.current
    val resources = LocalResources.current
    Row(
        modifier = Modifier.fillMaxWidth(),
        verticalAlignment = Alignment.Bottom,
        horizontalArrangement = Arrangement.spacedBy(20.dp, Alignment.CenterHorizontally)
    ) {
        metrics.forEach { metric ->
            Column(
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.spacedBy(2.5.dp, Alignment.Bottom)
            ) {
                Text(
                    text = metric.label,
                    color = MaterialTheme.colorScheme.workoutSecondaryContent,
                    style = MaterialTheme.typography.bodyExtraSmall,
                    textAlign = TextAlign.Center,
                    maxLines = 1
                )
                TightNumericText(
                    modifier = Modifier.semantics {
                        contentDescription = resources.getString(
                            R.string.wear_ambient_metric_cd,
                            metric.label.lowercase(),
                            metric.styledValue.text,
                        )
                    },
                    text = metric.styledValue,
                    color = Color.White,
                    style = MaterialTheme.typography.numeralSmall.copy(fontWeight = FontWeight.Medium),
                    textAlign = TextAlign.Center,
                )
            }
        }
    }
}

@Composable
private fun AmbientWorkoutTimeText(text: String) {
    Text(
        text = text,
        color = Color.White,
        style = MaterialTheme.typography.bodySmall,
        maxLines = 1
    )
}

private data class AmbientWorkoutOverlayModel(
    val phaseText: String,
    val exerciseName: String?,
    val metadataText: String?,
    val progressText: String?,
    val metrics: List<AmbientWorkoutMetric>
)

private data class AmbientWorkoutMetric(
    val label: String,
    val styledValue: AnnotatedString,
) {
    constructor(label: String, value: String) : this(label, AnnotatedString(value))
}

private fun ambientOverlayModel(
    exercise: Exercise?,
    context: Context,
    workoutState: WorkoutState,
    exerciseName: String?,
    metadataText: String?,
    progressText: String?,
    formatWeightForState: (Double, java.util.UUID?) -> String
): AmbientWorkoutOverlayModel {
    return AmbientWorkoutOverlayModel(
        phaseText = ambientPhaseText(context, workoutState),
        exerciseName = exerciseName ?: ambientPhaseText(context, workoutState),
        metadataText = metadataText,
        progressText = progressText,
        metrics = ambientMetrics(exercise, context, workoutState, formatWeightForState)
    )
}

private fun ambientMetrics(
    exercise: Exercise?,
    context: Context,
    workoutState: WorkoutState,
    formatWeightForState: (Double, java.util.UUID?) -> String
): List<AmbientWorkoutMetric> {
    return when (workoutState) {
        is WorkoutState.Set -> {
            when (val setData = workoutState.currentSetData) {
                is WeightSetData -> listOf(
                    AmbientWorkoutMetric(
                        label = context.getString(R.string.set_label_weight),
                        styledValue = wearWeight(formatWeightForState(setData.getWeight(), workoutState.equipmentId))
                    ),
                    AmbientWorkoutMetric(
                        label = context.getString(R.string.set_label_reps),
                        value = exercise.formatReps(setData.actualReps, context.getString(R.string.set_reps_per_side_suffix)),
                    )
                )
                is BodyWeightSetData -> listOf(
                    AmbientWorkoutMetric(
                        label = context.getString(R.string.set_label_weight),
                        styledValue = wearWeight(if (setData.additionalWeight == 0.0) {
                            context.getString(R.string.set_body_weight_abbrev)
                        } else {
                            formatWeightForState(setData.additionalWeight, workoutState.equipmentId)
                        })
                    ),
                    AmbientWorkoutMetric(
                        label = context.getString(R.string.set_label_reps),
                        value = exercise.formatReps(setData.actualReps, context.getString(R.string.set_reps_per_side_suffix)),
                    )
                )
                is TimedDurationSetData -> listOf(
                    AmbientWorkoutMetric(
                        label = context.getString(R.string.set_label_timer),
                        value = formatWorkoutDurationSecondsForDisplay((setData.endTimer / 1000).coerceAtLeast(0))
                    )
                )
                is EnduranceSetData -> listOf(
                    AmbientWorkoutMetric(
                        label = context.getString(R.string.set_label_timer),
                        value = formatWorkoutDurationSecondsForDisplay((setData.endTimer / 1000).coerceAtLeast(0))
                    )
                )
                else -> listOf(
                    AmbientWorkoutMetric(
                        label = context.getString(R.string.wear_ambient_label_set),
                        value = (workoutState.setIndex.toInt() + 1).toString(),
                    )
                )
            }
        }
        is WorkoutState.Rest -> {
            val restData = workoutState.currentSetData as? RestSetData
            listOf(
                AmbientWorkoutMetric(
                    label = context.getString(R.string.set_label_timer),
                    value = formatWorkoutDurationSecondsForDisplay((restData?.endTimer ?: 0).coerceAtLeast(0))
                )
            )
        }
        is WorkoutState.CalibrationLoadSelection -> listOf(
            AmbientWorkoutMetric(
                label = context.getString(R.string.wear_ambient_label_load),
                value = context.getString(R.string.wear_ambient_value_pick),
            )
        )
        is WorkoutState.CalibrationRIRSelection -> listOf(
            AmbientWorkoutMetric(
                label = context.getString(R.string.wear_ambient_label_rir),
                value = context.getString(R.string.wear_ambient_value_log),
            )
        )
        is WorkoutState.AutoRegulationRIRSelection -> listOf(
            AmbientWorkoutMetric(
                label = context.getString(R.string.wear_ambient_label_rir),
                value = context.getString(R.string.wear_ambient_value_log),
            )
        )
        is WorkoutState.Preparing -> listOf(
            AmbientWorkoutMetric(
                label = context.getString(R.string.wear_ambient_label_status),
                value = context.getString(R.string.wear_ambient_value_ready),
            )
        )
        is WorkoutState.Completed -> listOf(
            AmbientWorkoutMetric(
                label = context.getString(R.string.wear_ambient_label_status),
                value = context.getString(R.string.wear_done),
            )
        )
    }
}

private fun ambientPhaseText(context: Context, workoutState: WorkoutState): String =
    when (workoutState) {
        is WorkoutState.Preparing -> context.getString(R.string.wear_phase_preparing)
        is WorkoutState.Set -> context.getString(R.string.notif_timer_set)
        is WorkoutState.Rest -> context.getString(R.string.notif_timer_rest)
        is WorkoutState.Completed -> context.getString(R.string.wear_phase_complete)
        is WorkoutState.CalibrationLoadSelection -> context.getString(R.string.wear_phase_pick_load)
        is WorkoutState.CalibrationRIRSelection -> context.getString(R.string.wear_phase_log_rir)
        is WorkoutState.AutoRegulationRIRSelection -> context.getString(R.string.wear_phase_log_rir)
    }

private fun ambientDetailText(context: Context, workoutState: WorkoutState): String? =
    when (workoutState) {
        is WorkoutState.Set -> {
            val timerText = when (val setData = workoutState.currentSetData) {
                is TimedDurationSetData -> context.getString(
                    R.string.wear_detail_timer,
                    formatWorkoutDurationSecondsForDisplay(setData.startTimer / 1000),
                )
                is EnduranceSetData -> context.getString(R.string.wear_detail_timer_placeholder)
                else -> null
            }
            buildString {
                append(
                    context.getString(
                        R.string.wear_detail_set,
                        workoutState.setIndex.toInt() + 1,
                    )
                )
                if (!timerText.isNullOrBlank()) {
                    append(" ")
                    append(timerText)
                }
            }
        }
        is WorkoutState.Rest -> {
            context.getString(R.string.wear_detail_timer_placeholder)
        }
        is WorkoutState.CalibrationLoadSelection -> context.getString(R.string.wear_status_calibration)
        is WorkoutState.CalibrationRIRSelection -> context.getString(R.string.wear_status_calibration)
        is WorkoutState.AutoRegulationRIRSelection ->
            context.getString(R.string.wear_status_auto_regulation)
        else -> null
    }

@Preview(
    name = "Ambient Workout Overlay [Watch4 40mm]",
    group = "WorkoutScreen/Ambient",
    device = WearPreviewDevices.GALAXY_WATCH4_40MM,
    showBackground = true,
)
@Preview(
    name = "Ambient Workout Overlay [Watch7 44mm]",
    group = "WorkoutScreen/Ambient",
    device = WearPreviewDevices.GALAXY_WATCH7_44MM,
    showBackground = true,
)
@Composable
private fun AmbientWorkoutOverlayPreview() {
    MyWorkoutAssistantTheme {
        AmbientWorkoutOverlayContent(
            ambientState = AmbientState.Ambient(
                burnInProtectionRequired = true,
                updateTimeMillis = 60_000L
            ),
            model = AmbientWorkoutOverlayModel(
                phaseText = "Set",
                exerciseName = "Incline Dumbbell Press",
                metadataText = "Set 2/4",
                progressText = "4/18",
                metrics = listOf(
                    AmbientWorkoutMetric(label = "WEIGHT", styledValue = wearWeight("80")),
                    AmbientWorkoutMetric(label = "REPS", value = "8")
                )
            ),
            timeContent = {
                AmbientWorkoutTimeText("21:42")
            }
        )
    }
}
