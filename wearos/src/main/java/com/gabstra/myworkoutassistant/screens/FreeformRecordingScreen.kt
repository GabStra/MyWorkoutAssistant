package com.gabstra.myworkoutassistant.screens

import android.Manifest
import android.os.SystemClock
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.foundation.background
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.pager.VerticalPager
import androidx.compose.foundation.pager.rememberPagerState as rememberVerticalPagerState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.ui.draw.alpha
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.AccessTimeFilled
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.offset
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.navigation.NavController
import androidx.wear.compose.foundation.lazy.TransformingLazyColumn
import androidx.wear.compose.foundation.lazy.rememberTransformingLazyColumnState
import androidx.wear.compose.foundation.pager.rememberPagerState
import androidx.wear.compose.material3.Icon
import androidx.wear.compose.material3.MaterialTheme
import androidx.wear.compose.material3.ScreenScaffold
import androidx.wear.compose.material3.ScrollIndicator
import androidx.wear.compose.material3.ScrollIndicatorDefaults
import androidx.wear.compose.material3.SurfaceTransformation
import androidx.wear.compose.material3.Text
import androidx.wear.compose.material3.lazy.transformedHeight
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.composables.CurrentBattery
import com.gabstra.myworkoutassistant.composables.CurrentTime
import com.gabstra.myworkoutassistant.composables.CustomHorizontalPager
import com.gabstra.myworkoutassistant.composables.CustomDialogYesOnLongPress
import com.gabstra.myworkoutassistant.composables.FullScreenLoadingIndicator
import com.gabstra.myworkoutassistant.composables.HeartRateCircularChart
import com.gabstra.myworkoutassistant.composables.PermissionRequestDialog
import com.gabstra.myworkoutassistant.composables.styledMetricSuffixes
import com.gabstra.myworkoutassistant.composables.SetValueSection
import com.gabstra.myworkoutassistant.composables.TimeViewer
import com.gabstra.myworkoutassistant.composables.NumericLineHeightScale
import com.gabstra.myworkoutassistant.composables.ScalableFadingText
import com.gabstra.myworkoutassistant.composables.freeformReadoutLift
import com.gabstra.myworkoutassistant.composables.WearPrimaryButton
import com.gabstra.myworkoutassistant.composables.WearTonalButton
import com.gabstra.myworkoutassistant.composables.WorkoutPagerHeaderReservedHeight
import com.gabstra.myworkoutassistant.composables.WorkoutPagerLayoutTokens
import com.gabstra.myworkoutassistant.composables.WorkoutPagerPageSafeAreaPadding
import com.gabstra.myworkoutassistant.composables.rememberWearListTransformationSpec
import com.gabstra.myworkoutassistant.composables.transformedListItem
import com.gabstra.myworkoutassistant.composables.workoutPermissionMessage
import com.gabstra.myworkoutassistant.data.AppViewModel
import com.gabstra.myworkoutassistant.data.FreeformHeartRateSource
import com.gabstra.myworkoutassistant.data.HapticsViewModel
import com.gabstra.myworkoutassistant.data.Screen
import com.gabstra.myworkoutassistant.data.circleMask
import com.gabstra.myworkoutassistant.presentation.theme.tertiaryContent
import com.gabstra.myworkoutassistant.presentation.theme.numeralMicro
import com.gabstra.myworkoutassistant.services.FreeformHeartRateStatus
import com.gabstra.myworkoutassistant.services.FreeformRecordingFailure
import com.gabstra.myworkoutassistant.services.FreeformRecordingService
import com.gabstra.myworkoutassistant.services.FreeformRecordingState
import com.gabstra.myworkoutassistant.services.FreeformRecordingStatus
import com.gabstra.myworkoutassistant.services.isCalorieSourceStreaming
import com.gabstra.myworkoutassistant.services.freeformIndicatorBpm
import com.gabstra.myworkoutassistant.shared.MediumDarkGray
import com.gabstra.myworkoutassistant.shared.AppDatabase
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureJson
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureSessionEntity
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureSessionStatus
import com.gabstra.myworkoutassistant.shared.motion.isFreeformSession
import com.gabstra.myworkoutassistant.shared.running.DistanceUnit
import kotlinx.coroutines.delay
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/**
 * Dedicated ongoing freeform recording page. It reflects service-owned state, so it can be
 * reopened from the notification or home entry while the recording keeps running.
 */
@Composable
fun FreeformRecordingScreen(
    navController: NavController,
    viewModel: AppViewModel,
    hapticsViewModel: HapticsViewModel,
) {
    val state by viewModel.freeformRecordingUiState.collectAsState()
    val screenState by viewModel.screenState.collectAsState()
    var savedSession by remember { mutableStateOf<MotionCaptureSessionEntity?>(null) }
    // The service publishes SAVED before the recap entity is read from the database. Rendering
    // the saved layout in that gap briefly shows the recap-less fallback (message + Done) and
    // then replaces it with the stats, which reads as a one-frame flash. Hold the saving
    // presentation until the recap lookup settles so the saved layout is composed once.
    var savedSessionResolved by remember { mutableStateOf(false) }
    val recapContext = LocalContext.current
    LaunchedEffect(state.status, state.lastSavedSessionId, state.lastSavedStartedAtEpochMs) {
        savedSession = null
        savedSessionResolved = false
        if (state.status == FreeformRecordingStatus.SAVED) {
            savedSession = withContext(Dispatchers.IO) {
                val dao = AppDatabase.getDatabase(recapContext).motionCaptureSessionDao()
                val session = state.lastSavedSessionId?.let { dao.getById(it) }
                    ?: state.lastSavedStartedAtEpochMs?.let { startedAt ->
                        dao.getByStatus(MotionCaptureSessionStatus.COMPLETED.name)
                            .filter { it.startedAtEpochMs == startedAt && it.isFreeformSession() }
                            .singleOrNull()
                    }
                session?.takeIf {
                    it.status == MotionCaptureSessionStatus.COMPLETED.name && it.isFreeformSession()
                }
            }
            savedSessionResolved = true
        }
    }
    // The service selects exactly one source for the single live indicator while every enabled
    // source keeps streaming into its own recorded stream. Label and status therefore come from
    // the selected source's own snapshot rather than from an aggregate of all sources.
    val heartRateSource = state.heartRateSource
    val heartRateSourceState = heartRateSource?.let { state.heartRateSourceStates[it] }
    val heartRateStatus = heartRateSourceState?.status ?: state.heartRateStatus

    // The service reports the selected source and link state for the current session. Keep the
    // controller's own message when present so device names authored by the user (for example a
    // custom Polar or WHOOP name) are not replaced by the generic enum label.
    val heartRateSourceLabel = heartRateSource?.let { source ->
        stringResource(source.sourceLabelRes())
    }
    val heartRateStatusMessage =
        (heartRateSourceState?.message ?: state.heartRateStatusMessage)?.takeIf { it.isNotBlank() }
    val heartRateStatusText = if (heartRateStatus == FreeformHeartRateStatus.STREAMING) null else buildList {
        // The controller's message keeps user-authored device names; add the source family only
        // when that message would otherwise not identify it (for example "Connected. Waiting…").
        // With several enabled streams the live indicator must also name the one it displays,
        // even while that source is streaming without an extra status message.
        if (state.heartRateSources.size > 1 || heartRateSource?.isExternalDevice == true) {
            heartRateSourceLabel?.takeIf { label ->
                heartRateStatusMessage?.contains(label, ignoreCase = true) != true
            }?.let { add(it) }
        }
        heartRateStatusMessage?.let { add(it) }
    }.joinToString("\n").takeIf { it.isNotBlank() }

    val context = LocalContext.current
    var showPermissionDialog by remember { mutableStateOf(false) }
    var permissionsToRequest by remember { mutableStateOf(emptyList<String>()) }
    var startAfterPermissions by remember { mutableStateOf(false) }
    var permissionPromptShown by remember { mutableStateOf(false) }
    var showStartConfirmation by remember { mutableStateOf(false) }
    var showExitConfirmation by remember { mutableStateOf(false) }
    var showDiscardConfirmation by remember { mutableStateOf(false) }
    // The tap time of a pending stopwatch stop, so confirming later does not lengthen the record.
    var stopwatchStopAtElapsedMs by remember { mutableStateOf<Long?>(null) }
    var exitAfterStop by remember { mutableStateOf(false) }
    var exitAfterDiscard by remember { mutableStateOf(false) }
    val keepScreenOn by viewModel.keepScreenOn
    val showCalories by viewModel.calorieDisplayEnabled

    val permissionLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestMultiplePermissions()
    ) {
        showPermissionDialog = false
        permissionsToRequest = emptyList()
        FreeformRecordingService.refreshHeartRate(context)
        // A grant that arrived after the recording started (in-dialog or from system settings)
        // must be able to turn step-based moving pace on for the rest of the session.
        FreeformRecordingService.refreshMovementTracking(context)
        if (startAfterPermissions) {
            // The launcher only reports that the dialog finished. Re-read the actual grants from
            // the platform so any denied source permission can never fall through into a
            // recording that the service cannot collect as requested.
            val missing = FreeformRecordingService.missingFreeformStartPermissions(context)
            startAfterPermissions = false
            if (missing.isEmpty()) {
                viewModel.startFreeformRecording()
            } else {
                // Keep the rationale in front of the user instead of starting a degraded session.
                permissionPromptShown = true
                permissionsToRequest = missing
                showPermissionDialog = true
            }
        }
    }

    fun requestStartPermissionsOr(action: () -> Unit) {
        // A freeform start asks for the same categories as a normal workout start (heart rate,
        // notification) plus the union of permissions for every enabled
        // freeform heart-rate source, including external Polar/WHOOP straps. ACTIVITY_RECOGNITION
        // is requested only to read the low-power step signal; denying it still starts the
        // recording with an honest unavailable moving pace instead of blocking GPS distance.
        val missing = (
            FreeformRecordingService.missingFreeformStartPermissions(context) +
                listOfNotNull(FreeformRecordingService.missingOptionalMovementPermission(context))
            ).distinct()
        if (missing.isEmpty()) {
            action()
        } else {
            permissionPromptShown = true
            permissionsToRequest = missing
            showPermissionDialog = true
        }
    }

    val stopRecording = {
        hapticsViewModel.doGentleVibration()
        viewModel.stopFreeformRecording()
    }
    // Discard is deliberately separate from stop: it abandons the session instead of saving it.
    // The service owns the cleanup and notification, and navigation waits for its terminal state.
    val discardRecording = {
        hapticsViewModel.doGentleVibration()
        exitAfterDiscard = true
        FreeformRecordingService.discard(context)
    }
    val startRecording = {
        hapticsViewModel.doGentleVibration()
        startAfterPermissions = true
        requestStartPermissionsOr {
            startAfterPermissions = false
            viewModel.startFreeformRecording()
        }
    }
    val closePage = {
        hapticsViewModel.doGentleVibration()
        if (!navController.popBackStack()) {
            navController.navigate(Screen.WorkoutSelection.route) {
                popUpTo(0) { inclusive = true }
            }
        }
    }
    val returnHome = {
        navController.navigate(Screen.WorkoutSelection.route) {
            popUpTo(0) { inclusive = true }
            launchSingleTop = true
        }
    }

    // Back is consumed while the service prepares so the preparation cannot be abandoned
    // mid-transition. The only way out of an active recording is the confirmation below, which
    // stops and saves it; completed or idle pages exit directly.
    BackHandler {
        if (showStartConfirmation ||
            showExitConfirmation ||
            showDiscardConfirmation ||
            stopwatchStopAtElapsedMs != null ||
            exitAfterDiscard
        ) {
            return@BackHandler
        }
        when {
            state.status == FreeformRecordingStatus.STARTING ||
                state.status == FreeformRecordingStatus.STOPPING -> Unit
            state.isActive -> showExitConfirmation = true
            else -> closePage()
        }
    }

    // A confirmed exit stops first and leaves only after the service reached a terminal state, so
    // closing the page can never hide a still-running recording.
    LaunchedEffect(state.status, exitAfterStop, exitAfterDiscard) {
        if (exitAfterStop && !state.isActive) {
            exitAfterStop = false
        }
        if (exitAfterDiscard && !state.isActive) {
            exitAfterDiscard = false
            returnHome()
        }
    }

    // Keep-screen-on mirrors the exercise controls: when it is off, the app may dim after the
    // normal delay; when it is on, dimming is suspended. Dialogs always hold the screen.
    LaunchedEffect(
        state.status,
        keepScreenOn,
        showStartConfirmation,
        showExitConfirmation,
        showDiscardConfirmation,
        stopwatchStopAtElapsedMs,
        exitAfterStop,
        exitAfterDiscard,
    ) {
        val dialogVisible = showStartConfirmation ||
            stopwatchStopAtElapsedMs != null ||
            showExitConfirmation ||
            showDiscardConfirmation
        when {
            dialogVisible || exitAfterStop || exitAfterDiscard ->
                viewModel.setDimming(false)
            state.status == FreeformRecordingStatus.RECORDING ->
                viewModel.setDimming(!keepScreenOn)
            state.isActive -> viewModel.setDimming(false)
            !state.isActive -> viewModel.setDimming(false)
        }
    }

    var nowEpochMs by remember { mutableLongStateOf(System.currentTimeMillis()) }
    LaunchedEffect(state.status, state.startedAtEpochMs) {
        while (state.status == FreeformRecordingStatus.RECORDING) {
            nowEpochMs = System.currentTimeMillis()
            delay(1_000L)
        }
    }

    // The service owns heart-rate measurement for the lifetime of the recording. This page asks
    // for the union of every enabled source's permissions once, including while sensors warm up in
    // STARTING; the chart reads the service's live value. A single missing source permission must
    // still surface even when the live indicator currently points at a permitted source.
    LaunchedEffect(state.status, state.heartRateSelected, state.heartRateSources) {
        if (permissionPromptShown ||
            !state.heartRateSelected ||
            state.heartRateSources.isEmpty() ||
            (state.status != FreeformRecordingStatus.STARTING &&
                state.status != FreeformRecordingStatus.RECORDING)
        ) {
            return@LaunchedEffect
        }
        val missing = FreeformRecordingService.missingHeartRatePermissions(context)
            // A recording started elsewhere was already past this page's start dialog, which
            // requests notification with the normal workout set; do not re-prompt it while active.
            .filterNot { it == Manifest.permission.POST_NOTIFICATIONS }
        if (missing.isNotEmpty()) {
            permissionPromptShown = true
            permissionsToRequest = missing
            showPermissionDialog = true
        }
    }

    // Returning from system settings after granting ACTIVITY_RECOGNITION must recover the step
    // source mid-session instead of waiting for the next recording.
    val lifecycleOwner = LocalLifecycleOwner.current
    DisposableEffect(lifecycleOwner) {
        val observer = LifecycleEventObserver { _, event ->
            if (event == Lifecycle.Event.ON_RESUME && viewModel.freeformRecordingUiState.value.isActive) {
                FreeformRecordingService.refreshMovementTracking(context)
            }
        }
        lifecycleOwner.lifecycle.addObserver(observer)
        onDispose { lifecycleOwner.lifecycle.removeObserver(observer) }
    }

    if (showPermissionDialog) {
        PermissionRequestDialog(
            title = stringResource(R.string.wear_workout_permissions),
            message = workoutPermissionMessage(permissionsToRequest),
            onContinue = {
                showPermissionDialog = false
                permissionLauncher.launch(permissionsToRequest.toTypedArray())
            },
            onDismiss = {
                showPermissionDialog = false
                permissionsToRequest = emptyList()
                // "Not now" still cancels when a mandatory permission is missing. If only the
                // optional step permission was pending, start anyway: movement pace is unknown,
                // but the recording and GPS distance remain available.
                val mandatoryMissing =
                    FreeformRecordingService.missingFreeformStartPermissions(context)
                if (startAfterPermissions && mandatoryMissing.isEmpty()) {
                    startAfterPermissions = false
                    viewModel.startFreeformRecording()
                } else {
                    startAfterPermissions = false
                }
            },
        )
    }

    // Starting from this page mirrors the home entry: the long-press confirmation happens first,
    // then permissions are requested, and the service is only asked to start after that request
    // returns. The service keeps the page in its preparation state until capture is established.
    CustomDialogYesOnLongPress(
        show = showStartConfirmation,
        title = stringResource(R.string.freeform_recording_start),
        message = stringResource(R.string.freeform_capture_record),
        handleYesClick = {
            showStartConfirmation = false
            startRecording()
        },
        handleNoClick = {
            showStartConfirmation = false
            hapticsViewModel.doGentleVibration()
        },
        closeTimerInMillis = 5000,
        handleOnAutomaticClose = {
            showStartConfirmation = false
        },
        onVisibilityChange = { isVisible ->
            if (isVisible) {
                viewModel.setDimming(false)
            } else {
                viewModel.reEvaluateDimmingForCurrentState()
            }
        },
    )

    CustomDialogYesOnLongPress(
        show = showExitConfirmation,
        title = stringResource(R.string.freeform_recording_exit_title),
        // Confirming an active recording stops and saves it, so spell that out instead of
        // suggesting the page can be left while recording continues.
        message = stringResource(
            if (state.isActive) {
                R.string.freeform_recording_exit_active_stop_message
            } else {
                R.string.freeform_recording_exit_message
            },
        ),
        handleYesClick = {
            showExitConfirmation = false
            if (state.isActive) {
                exitAfterStop = true
                stopRecording()
            } else {
                closePage()
            }
        },
        handleNoClick = {
            showExitConfirmation = false
            hapticsViewModel.doGentleVibration()
        },
        closeTimerInMillis = 5000,
        handleOnAutomaticClose = {
            showExitConfirmation = false
        },
        onVisibilityChange = { isVisible ->
            if (isVisible) {
                viewModel.setDimming(false)
            } else {
                viewModel.reEvaluateDimmingForCurrentState()
            }
        },
    )

    CustomDialogYesOnLongPress(
        show = showDiscardConfirmation,
        title = stringResource(R.string.wear_discard_recording),
        message = stringResource(R.string.freeform_recording_discard_confirmation),
        handleYesClick = {
            showDiscardConfirmation = false
            if (state.canDiscardRecording()) {
                discardRecording()
            } else {
                hapticsViewModel.doGentleVibration()
            }
        },
        handleNoClick = {
            showDiscardConfirmation = false
            hapticsViewModel.doGentleVibration()
        },
        closeTimerInMillis = 5000,
        handleOnAutomaticClose = {
            showDiscardConfirmation = false
        },
        onVisibilityChange = { isVisible ->
            if (isVisible) {
                viewModel.setDimming(false)
            } else {
                viewModel.reEvaluateDimmingForCurrentState()
            }
        },
    )

    CustomDialogYesOnLongPress(
        show = stopwatchStopAtElapsedMs != null && state.status == FreeformRecordingStatus.RECORDING,
        title = stringResource(R.string.freeform_stopwatch_title),
        message = stringResource(R.string.freeform_stopwatch_stop_message),
        handleYesClick = {
            stopwatchStopAtElapsedMs?.let {
                FreeformRecordingService.setStopwatchRunning(context, running = false, atElapsedMs = it)
            }
            stopwatchStopAtElapsedMs = null
            hapticsViewModel.doGentleVibration()
        },
        handleNoClick = {
            stopwatchStopAtElapsedMs = null
            hapticsViewModel.doGentleVibration()
        },
        closeTimerInMillis = 5000,
        handleOnAutomaticClose = {
            stopwatchStopAtElapsedMs = null
        },
        onVisibilityChange = { isVisible ->
            if (isVisible) {
                viewModel.setDimming(false)
            } else {
                viewModel.reEvaluateDimmingForCurrentState()
            }
        },
    )

    if (state.status == FreeformRecordingStatus.STARTING) {
        // The preparation state intentionally omits the edge clock/battery bar.
        FreeformRecordingPreparation(heartRateStatusText = heartRateStatusText)
        return
    }

    // Match the exercise screen: whenever heart rate is configured for the session, the recording
    // page hosts the same zone ring. Disconnected/preparing/unavailable sources therefore show the
    // ring's own SensorsOff state and grey segments instead of disappearing, while the value only
    // becomes numeric once the selected source is genuinely streaming.
    val showHeartRateOverlay = showsFreeformHeartRateOverlay(
        status = state.status,
        heartRateSelected = state.heartRateSelected,
    )
    val pageCount = freeformHorizontalPageCount(state.status)
    val currentPageCount by rememberUpdatedState(pageCount)
    val pagerState = rememberPagerState(
        initialPage = FreeformHorizontalPage.RECORDING.ordinal,
        pageCount = { currentPageCount },
    )
    LaunchedEffect(state.status) {
        if (state.status != FreeformRecordingStatus.RECORDING) {
            stopwatchStopAtElapsedMs = null
        }
        if (state.status == FreeformRecordingStatus.SAVED) {
            pagerState.scrollToPage(FreeformHorizontalPage.RECORDING.ordinal)
        }
    }
    val fontScaleIncrease = (LocalDensity.current.fontScale - 1f).coerceAtLeast(0f)
    val extraHeaderSpace = 50.dp * fontScaleIncrease
    val extraHeaderTopPadding = 30.dp * fontScaleIncrease

    Box(modifier = Modifier.fillMaxSize()) {
        CustomHorizontalPager(
            modifier = Modifier.fillMaxSize(),
            pagerState = pagerState,
            animatePages = false,
            beyondViewportPageCount = 1,
            movingPlaceholder = null,
            indicatorModifier = if (showHeartRateOverlay && pagerState.currentPage == FreeformHorizontalPage.RECORDING.ordinal) {
                Modifier.offset(y = 4.dp)
            } else Modifier,
        ) { pageIndex ->
            when (FreeformHorizontalPage.entries[pageIndex]) {
                FreeformHorizontalPage.RECORDING -> {
                    FreeformRecordingStatusPage(
                        extraHeaderSpace = extraHeaderSpace,
                        state = state,
                        savedSession = savedSession,
                        savedSessionResolved = savedSessionResolved,
                        nowEpochMs = nowEpochMs,
                        distanceUnit = viewModel.workoutStore.distanceUnit,
                        showCalories = showCalories,
                        heartRateStatusText = heartRateStatusText,
                        showHeartRateOverlay = showHeartRateOverlay,
                        heartRateOverlay = if (showHeartRateOverlay) {
                            {
                                FreeformHeartRateIndicator(
                                    state = state,
                                    appViewModel = viewModel,
                                    hapticsViewModel = hapticsViewModel,
                                    age = screenState.userAge,
                                    measuredMaxHeartRate = screenState.measuredMaxHeartRate,
                                    restingHeartRate = screenState.restingHeartRate,
                                    onCycleSource = {
                                        nextStreamingFreeformSource(FreeformRecordingService.state.value)?.let { next ->
                                            if (FreeformRecordingService.selectLiveHeartRateSource(context, next)) {
                                                hapticsViewModel.doGentleVibration()
                                            }
                                        }
                                    },
                                )
                            }
                        } else {
                            null
                        },
                        onStartClick = {
                            hapticsViewModel.doGentleVibration()
                            showStartConfirmation = true
                        },
                        onStopClick = stopRecording,
                        onCloseClick = closePage,
                    )
                }

                FreeformHorizontalPage.CONTROLS -> {
                    Box(
                        modifier = Modifier
                            .fillMaxSize()
                            .clipToBounds()
                    ) {
                        FreeformRecordingControlsPage(
                            extraHeaderSpace = extraHeaderSpace,
                            keepScreenOn = keepScreenOn,
                            canDiscardRecording = state.canDiscardRecording(),
                            onToggleKeepScreenOn = {
                                hapticsViewModel.doGentleVibration()
                                viewModel.toggleKeepScreenOn()
                            },
                            onDiscardRecordingClick = {
                                hapticsViewModel.doGentleVibration()
                                showDiscardConfirmation = true
                            },
                        )
                    }
                }

                FreeformHorizontalPage.STOPWATCH -> {
                    FreeformStopwatchPage(
                        extraHeaderSpace = extraHeaderSpace,
                        stopwatch = state.stopwatch,
                        onStartClick = {
                            hapticsViewModel.doGentleVibration()
                            FreeformRecordingService.setStopwatchRunning(
                                context, running = true, atElapsedMs = SystemClock.elapsedRealtime(),
                            )
                        },
                        onStopClick = {
                            hapticsViewModel.doGentleVibration()
                            stopwatchStopAtElapsedMs = SystemClock.elapsedRealtime()
                        },
                    )
                }
            }
        }

        FreeformRecordingTopBar(extraHeaderSpace, extraHeaderTopPadding, modifier = Modifier.align(Alignment.TopCenter))
    }
}

@Composable
internal fun FreeformRecordingStatusPage(
    extraHeaderSpace: Dp,
    state: FreeformRecordingState,
    savedSession: MotionCaptureSessionEntity?,
    // Production passes the real lookup state; previews and tests default to a settled recap.
    savedSessionResolved: Boolean = true,
    nowEpochMs: Long,
    distanceUnit: DistanceUnit,
    showCalories: Boolean,
    heartRateStatusText: String?,
    showHeartRateOverlay: Boolean,
    heartRateOverlay: (@Composable () -> Unit)?,
    onStartClick: () -> Unit,
    onStopClick: () -> Unit,
    onCloseClick: () -> Unit,
    // Previews open a specific vertical metric page; production always starts on the timer.
    initialMetricPage: Int = 0,
) {
    val scrollState = rememberTransformingLazyColumnState()
    val spec = rememberWearListTransformationSpec()
    // SAVED is published by the service before the recap entity has been read. Keep the same
    // presentation as STOPPING during that window so the message and Done action never render
    // ahead of the recap and then disappear in the next frame.
    val savedLayoutPending = state.status == FreeformRecordingStatus.SAVED && !savedSessionResolved
    // Mirror the exercise pager page composition: reserve the header/indicator band on the page
    // container first, then clip against the heart-rate ring and inset the content horizontally.
    // The circular mask is applied to the list itself below, not the whole scaffold: masking the
    // scaffold also sliced the right-edge scroll indicator into a near-invisible sliver exactly
    // when the freeform content overflowed the viewport.
    //
    // The pager's bottom content padding exists to clear the heart-rate ring's bottom readout
    // ("142 / Z2"). Status pages that do not compose the ring (idle, saving, saved and the
    // stop-failed recovery page) only need clearance for the pager indicator. Reserving the full
    // ring band there left ~40 dp of dead space and pushed the full-width "Stop recording" retry
    // pill under the fold on the 40 mm display, where it was captured sliced in half.
    val pageBottomInset = if (showHeartRateOverlay) {
        WorkoutPagerPageSafeAreaPadding.calculateBottomPadding() + FreeformHeartRateReadoutInset +
            freeformReadoutLift(LocalDensity.current.fontScale)
    } else {
        FreeformStatusPageBottomInset
    }
    val pageModifier = Modifier
        .fillMaxSize()
        .padding(
            top = WorkoutPagerPageSafeAreaPadding.calculateTopPadding(),
            bottom = pageBottomInset,
        )
        .padding(top = extraHeaderSpace)
        .clipToBounds()

    BoxWithConstraints(modifier = Modifier.fillMaxSize()) {
        // The 40 mm page leaves only ~121 dp between the pager header and the bottom safe area;
        // two full-width action pills cannot fit there. Use the measured viewport (not the
        // configuration, which previews do not update) so the compact action row is chosen only
        // on genuinely short round displays.
        val compactViewport = maxHeight < FreeformCompactStatusViewportHeight ||
            LocalDensity.current.fontScale > 1.1f || state.messageRes() != null
        val compactTimer = maxWidth <= 200.dp
        Box(modifier = Modifier.fillMaxSize()) {
        if (state.status == FreeformRecordingStatus.RECORDING && state.startedAtEpochMs != null) {
            FreeformLiveMetricPages(
                state = state, nowEpochMs = nowEpochMs, distanceUnit = distanceUnit,
                showCalories = showCalories, heartRateStatusText = heartRateStatusText,
                compactTimer = compactTimer,
                modifier = pageModifier,
                initialPage = initialMetricPage,
            )
        } else if (state.status == FreeformRecordingStatus.SAVED && !savedLayoutPending) {
            FreeformSavedRecapPage(
                state = state, savedSession = savedSession, distanceUnit = distanceUnit,
                extraHeaderSpace = extraHeaderSpace, onCloseClick = onCloseClick,
            )
        } else {
        ScreenScaffold(
            modifier = Modifier.fillMaxSize(),
            scrollState = scrollState,
            scrollIndicator = {
                ScrollIndicator(
                    state = scrollState,
                    colors = ScrollIndicatorDefaults.colors(
                        indicatorColor = MaterialTheme.colorScheme.onBackground,
                        trackColor = MediumDarkGray,
                    ),
                )
            },
        ) { _ ->
            TransformingLazyColumn(
                state = scrollState,
                modifier = pageModifier
                    .then(
                        if (showHeartRateOverlay) {
                            Modifier.circleMask(radiusOffset = 16.dp, fadeWidth = 5.dp)
                        } else {
                            Modifier
                        }
                    )
                    .padding(horizontal = WorkoutPagerLayoutTokens.OverlayContentHorizontalPadding)
                    .testTag("freeformStatsList"),
                // Match the exercise set pages: an inset inside the scroll keeps the first
                // composed row clear of the list's circle-mask fade band, while content that
                // scrolls into the band still dissolves. The scaffold indicator stays outside
                // the mask so it remains visible.
                contentPadding = PaddingValues(top = 4.dp),
                verticalArrangement = Arrangement.spacedBy(if (compactViewport) 4.dp else 6.dp),
            ) {
                // Non-recording states (idle, saving, saved, failed) keep their localized titles;
                // only the active recording swaps the title for the elapsed timer.
                item {
                    // A ListHeader reserves a tall list-row band above the recap. On the 40 mm
                    // viewport that band alone consumed most of the remaining height, so this
                    // title stays a lightweight centered text item (with a slightly smaller role
                    // on short viewports) instead of a Material list header.
                    Text(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(horizontal = 16.dp, vertical = 2.dp)
                            .transformedListItem(this, spec),
                        text = stringResource(
                            if (savedLayoutPending) {
                                R.string.freeform_recording_saving
                            } else {
                                state.titleRes()
                            }
                        ),
                        style = if (compactViewport) {
                            MaterialTheme.typography.titleMedium
                        } else {
                            MaterialTheme.typography.titleLarge
                        },
                        textAlign = TextAlign.Center,
                        color = MaterialTheme.colorScheme.onBackground,
                    )
                }
            // Preserve the compact timer while making the selected link truthful: an external
            // Polar/WHOOP session shows its connecting, streaming, unavailable, or disconnected
            // message instead of looking like the watch sensor (or a live zero-BPM reading).
            heartRateStatusText?.takeIf {
                state.heartRateSelected &&
                    state.status == FreeformRecordingStatus.RECORDING
            }?.let { statusText ->
                val activeHeartRateStatus = state.heartRateSource
                    ?.let { state.heartRateSourceStates[it]?.status }
                    ?: state.heartRateStatus
                val isProblem = activeHeartRateStatus == FreeformHeartRateStatus.UNAVAILABLE ||
                    activeHeartRateStatus == FreeformHeartRateStatus.DISCONNECTED
                item {
                    Text(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(horizontal = 12.dp)
                            .transformedListItem(this, spec),
                        text = statusText,
                        style = MaterialTheme.typography.bodySmall,
                        textAlign = TextAlign.Center,
                        color = if (isProblem) {
                            MaterialTheme.colorScheme.error
                        } else {
                            MaterialTheme.colorScheme.onSurfaceVariant
                        },
                    )
                }
            }

            state.messageRes()?.takeUnless { savedLayoutPending }?.let { messageRes ->
                item {
                    Text(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(horizontal = 12.dp)
                            .transformedListItem(this, spec),
                        text = stringResource(messageRes),
                        style = if (compactViewport) {
                            MaterialTheme.typography.bodyExtraSmall
                        } else {
                            MaterialTheme.typography.bodySmall
                        },
                        textAlign = TextAlign.Center,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
            }

            if (state.status == FreeformRecordingStatus.FAILED &&
                state.failure == FreeformRecordingFailure.STOP_FAILED
            ) {
                // Only a failed stop keeps a retry action; a live recording has no inline stop.
                item {
                    WearPrimaryButton(
                        modifier = Modifier
                            .fillMaxWidth()
                            .transformedHeight(this, spec),
                        transformation = SurfaceTransformation(spec),
                        text = stringResource(R.string.freeform_recording_stop),
                        onClick = onStopClick,
                    )
                }
            }
            if (!state.isActive && !savedLayoutPending) {
                val showStartAction = state.status == FreeformRecordingStatus.IDLE ||
                    state.status == FreeformRecordingStatus.FAILED
                if (showStartAction && compactViewport) {
                    // Two stacked 52dp pills do not fit the 40 mm viewport: the Done pill was
                    // captured as an unlabeled sliver at the bottom edge. Pair them so both
                    // actions remain readable; labels may wrap inside their half-width column.
                    item {
                        Row(
                            modifier = Modifier
                                .fillMaxWidth()
                                .transformedListItem(this, spec),
                            horizontalArrangement = Arrangement.spacedBy(6.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            WearTonalButton(
                                modifier = Modifier.weight(1f),
                                text = stringResource(R.string.wear_start),
                                onClick = onStartClick,
                            )
                            WearTonalButton(
                                modifier = Modifier.weight(1f),
                                text = stringResource(R.string.freeform_recording_done),
                                onClick = onCloseClick,
                            )
                        }
                    }
                } else {
                    if (showStartAction) {
                        item {
                            WearTonalButton(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .transformedHeight(this, spec),
                                transformation = SurfaceTransformation(spec),
                                text = stringResource(R.string.freeform_recording_start),
                                onClick = onStartClick,
                            )
                        }
                    }
                    item {
                        WearTonalButton(
                            modifier = Modifier
                                .fillMaxWidth()
                                .transformedHeight(this, spec),
                            transformation = SurfaceTransformation(spec),
                            text = stringResource(R.string.freeform_recording_done),
                            onClick = onCloseClick,
                        )
                    }
                }
            }
            }
        }

        }
        // The ring belongs only to the recording page, so it is composed here instead of as a
        // pager-wide overlay that could leak onto the controls page.
        heartRateOverlay?.invoke()
    }
}
}

@Composable
private fun FreeformSavedRecapPage(
    state: FreeformRecordingState,
    savedSession: MotionCaptureSessionEntity?,
    distanceUnit: DistanceUnit,
    extraHeaderSpace: Dp,
    onCloseClick: () -> Unit,
) {
    val scrollState = rememberScrollState()
    val config = remember(savedSession?.sensorConfigJson) {
        savedSession?.sensorConfigJson?.let { json ->
            runCatching { MotionCaptureJson.sensorConfigFromJson(json) }.getOrNull()
        }
    }
    val summary = config?.runSummary
    val duration = if (state.failure == FreeformRecordingFailure.INTERRUPTED) {
        summary?.durationMillis
    } else {
        savedSession?.endedAtEpochMs?.let { (it - savedSession.startedAtEpochMs).coerceAtLeast(0L) }
    }
    val recapPace = resolveFreeformRecapPace(summary)
    ScreenScaffold(
        scrollState = scrollState,
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(0.dp),
        scrollIndicator = {
            ScrollIndicator(state = scrollState, colors = ScrollIndicatorDefaults.colors(
                indicatorColor = MaterialTheme.colorScheme.onBackground, trackColor = MediumDarkGray))
        },
    ) { _ ->
        Column(
            modifier = Modifier.fillMaxSize()
                .padding(
                    top = WorkoutPagerHeaderReservedHeight + extraHeaderSpace,
                    bottom = FreeformStatusPageBottomInset,
                )
                .clipToBounds()
                .verticalScroll(scrollState)
                .testTag("freeformStatsList")
                .padding(start = 25.dp, end = 25.dp, top = 4.dp, bottom = 28.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            Text(text = stringResource(state.titleRes()), style = MaterialTheme.typography.titleMedium,
                textAlign = TextAlign.Center, color = MaterialTheme.colorScheme.onBackground)
            if (savedSession != null) {
                FreeformSessionRecap(
                    durationMillis = duration, distanceMeters = summary?.totalDistanceMeters,
                    paceDurationMillis = recapPace?.durationMillis,
                    isMovingPace = recapPace?.isMovingPace == true,
                    paceDistanceMeters = summary?.movingDistanceMeters ?: summary?.totalDistanceMeters,
                    caloriesText = config?.freeformCaloriesKcal?.let {
                        stringResource(R.string.wear_recap_calories_value, it)
                    },
                    distanceUnit = distanceUnit, modifier = Modifier.fillMaxWidth(),
                )
            }
            config?.stopwatchRecordsMillis?.takeIf { it.isNotEmpty() }?.let { records ->
                Column(horizontalAlignment = Alignment.CenterHorizontally) {
                    Text(text = stringResource(R.string.freeform_stopwatch_title),
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                    FreeformStopwatchRecords(records)
                }
            }
            state.messageRes()?.let { message ->
                Text(text = stringResource(message), style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant, textAlign = TextAlign.Center)
            }
            WearTonalButton(
                modifier = Modifier.widthIn(max = 150.dp).fillMaxWidth().testTag("freeformRecapDone"),
                text = stringResource(R.string.freeform_recording_done), onClick = onCloseClick,
            )
        }
    }
}

private enum class FreeformMetricPage { TIMER, RUNNING, STATUS }

@Composable
private fun FreeformTimerMetrics(
    elapsedSeconds: Int,
    calories: String?,
    compact: Boolean,
    viewportHeight: Dp,
) {
    val density = LocalDensity.current
    val header = with(density) {
        val base = MaterialTheme.typography.bodyExtraSmall
        if (viewportHeight < 85.dp && calories != null) {
            base.copy(fontSize = minOf(base.fontSize.toDp(), 12.dp).toSp(), lineHeight = minOf(base.lineHeight.toDp(), 14.dp).toSp())
        } else base
    }
    val timer = if (compact) MaterialTheme.typography.numeralExtraSmall else MaterialTheme.typography.numeralSmall
    val calorieHeight = if (compact) 18.dp else 22.dp
    val gap = if (viewportHeight < 85.dp) 1.dp else 2.5.dp
    val measurer = rememberTextMeasurer()
    SetValueSection(
        label = stringResource(R.string.run_label_elapsed),
        headerStyle = header,
        headerToValueSpacing = gap,
    ) {
        BoxWithConstraints(Modifier.fillMaxWidth(), contentAlignment = Alignment.Center) {
            val width = constraints.maxWidth
            val showCalories = calories != null
            // Fit the longest timer once; neither ticking nor adding hour digits moves the rows.
            val timerStyle = remember(timer, header, measurer, density, width, viewportHeight, showCalories, calorieHeight) {
                with(density) {
                    val labelHeight = measurer.measure("0", header).size.height.toDp() + gap
                    val reserved = if (showCalories) labelHeight * 2 + calorieHeight + 4.dp else labelHeight
                    val available = (viewportHeight - reserved).coerceAtLeast(16.dp)
                    val fullWidth = measurer.measure("88:88:88", timer).size.width
                    val size = minOf(timer.fontSize.toDp() * minOf(1f, width.toFloat() / fullWidth), available).toSp()
                    timer.copy(fontSize = size, lineHeight = size * NumericLineHeightScale)
                }
            }
            TimeViewer(seconds = elapsedSeconds, color = MaterialTheme.colorScheme.onBackground, style = timerStyle)
        }
    }
    if (calories != null) {
        SetValueSection(
            label = stringResource(R.string.set_label_calories),
            headerStyle = header,
            headerToValueSpacing = gap,
        ) {
            ScalableFadingText(
                modifier = Modifier.fillMaxWidth().height(calorieHeight),
                text = styledMetricSuffixes(calories, MaterialTheme.colorScheme.tertiaryContent, "kcal"),
                style = MaterialTheme.typography.numeralMicro,
                minTextSize = 10.sp,
                color = MaterialTheme.colorScheme.onBackground,
            )
        }
    }
}

@Composable
private fun FreeformLiveMetricPages(
    state: FreeformRecordingState,
    nowEpochMs: Long,
    distanceUnit: DistanceUnit,
    showCalories: Boolean,
    heartRateStatusText: String?,
    compactTimer: Boolean,
    modifier: Modifier = Modifier,
    initialPage: Int = 0,
) {
    val statusText = heartRateStatusText?.takeIf { state.heartRateSelected }
    val message = state.messageRes()?.let { stringResource(it) }
    val pages = buildList {
        add(FreeformMetricPage.TIMER)
        if (state.runningGpsEnabled) add(FreeformMetricPage.RUNNING)
        if (statusText != null || message != null) add(FreeformMetricPage.STATUS)
    }
    val pagerState = rememberVerticalPagerState(initialPage = initialPage, pageCount = { pages.size })
    var indicatorVisible by remember { mutableStateOf(true) }
    LaunchedEffect(pagerState.currentPage, pagerState.isScrollInProgress, pages.size) {
        indicatorVisible = true
        if (!pagerState.isScrollInProgress) {
            delay(2_500)
            indicatorVisible = false
        }
    }
    val indicatorAlpha by animateFloatAsState(
        targetValue = if (indicatorVisible) 1f else 0f,
        animationSpec = tween(250), label = "freeform_vertical_page_indicator",
    )
    Box(modifier = Modifier.fillMaxSize()) {
        VerticalPager(
            state = pagerState,
            beyondViewportPageCount = 1,
            modifier = modifier.testTag("freeformVerticalPager"),
        ) { index ->
            BoxWithConstraints(Modifier.fillMaxSize().padding(horizontal = 32.dp, vertical = 2.dp)) {
                val viewportHeight = maxHeight
                val elapsedSeconds = ((nowEpochMs - (state.startedAtEpochMs ?: nowEpochMs)) / 1_000L)
                    .coerceAtLeast(0L).toInt()
                Column(
                    modifier = Modifier.fillMaxWidth()
                        .verticalScroll(rememberScrollState())
                        .heightIn(min = viewportHeight),
                    horizontalAlignment = Alignment.CenterHorizontally,
                    verticalArrangement = Arrangement.SpaceEvenly,
                ) {
                    if (pages[index] == FreeformMetricPage.RUNNING) {
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(4.dp),
                            modifier = Modifier.testTag("freeformSecondaryElapsed_${pages[index].name}"),
                        ) {
                            Icon(imageVector = Icons.Filled.AccessTimeFilled,
                                contentDescription = stringResource(R.string.page_header_cd_clock),
                                modifier = Modifier.size(12.dp),
                                tint = MaterialTheme.colorScheme.onSurfaceVariant)
                            TimeViewer(
                                seconds = elapsedSeconds,
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                                style = MaterialTheme.typography.numeralMicro,
                            )
                        }
                    }
                    when (pages[index]) {
                        FreeformMetricPage.TIMER -> {
                            FreeformTimerMetrics(
                                elapsedSeconds = elapsedSeconds,
                                calories = if (showCalories && state.calorieEstimateAvailable && state.isCalorieSourceStreaming()) {
                                    stringResource(R.string.set_calories_value, state.caloriesKcal)
                                } else null,
                                compact = compactTimer,
                                viewportHeight = viewportHeight,
                            )
                        }
                        FreeformMetricPage.RUNNING -> FreeformDistancePace(
                            distanceMeters = state.runDistanceMeters ?: 0.0,
                            elapsedMillis = state.runMovingDurationMillis ?: 0L,
                            distanceUnit = distanceUnit,
                            modifier = Modifier.fillMaxWidth(),
                            isMovingPace = true,
                            paceDistanceMeters = state.runMovingDistanceMeters ?: state.runDistanceMeters ?: 0.0,
                            largerValues = true,
                        )
                        FreeformMetricPage.STATUS -> {
                            val activeStatus = state.heartRateSource?.let { state.heartRateSourceStates[it]?.status }
                                ?: state.heartRateStatus
                            val textStyle = if (LocalDensity.current.fontScale > 1.1f) {
                                MaterialTheme.typography.bodyExtraSmall
                            } else {
                                MaterialTheme.typography.bodySmall
                            }
                            statusText?.let {
                                Text(it, modifier = Modifier.fillMaxWidth(), style = textStyle,
                                    textAlign = TextAlign.Center, color = if (activeStatus == FreeformHeartRateStatus.UNAVAILABLE ||
                                        activeStatus == FreeformHeartRateStatus.DISCONNECTED) MaterialTheme.colorScheme.error
                                    else MaterialTheme.colorScheme.onSurfaceVariant)
                            }
                            message?.let {
                                Text(it, modifier = Modifier.fillMaxWidth(), style = textStyle,
                                    textAlign = TextAlign.Center, color = MaterialTheme.colorScheme.onSurfaceVariant)
                            }
                        }
                    }
                }
            }
        }
        if (pages.size > 1) {
            Column(
                modifier = Modifier.align(Alignment.CenterEnd).padding(end = 25.dp)
                    .alpha(indicatorAlpha).testTag("freeformVerticalPageIndicator"),
                verticalArrangement = Arrangement.spacedBy(4.dp),
            ) {
                pages.indices.forEach { index ->
                    Box(Modifier.size(4.dp).background(
                        if (pagerState.currentPage == index) MaterialTheme.colorScheme.onSurface
                        else MaterialTheme.colorScheme.onSurface.copy(alpha = 0.3f), CircleShape))
                }
            }
        }
    }
}

/**
 * The freeform recording page's live heart-rate ring. It is the exact rendering path used while a
 * recording is active: the selected source, link state and BPM all come from the one service state
 * snapshot, so a disconnected link can never display a retained reading.
 */
@Composable
internal fun FreeformHeartRateIndicator(
    state: FreeformRecordingState,
    appViewModel: AppViewModel,
    hapticsViewModel: HapticsViewModel,
    age: Int,
    measuredMaxHeartRate: Int?,
    restingHeartRate: Int?,
    onCycleSource: () -> Unit,
    modifier: Modifier = Modifier,
) {
    HeartRateCircularChart(
        modifier = modifier
            .fillMaxSize()
            .clipToBounds(),
        appViewModel = appViewModel,
        hapticsViewModel = hapticsViewModel,
        hr = state.freeformIndicatorBpm(),
        age = age,
        measuredMaxHeartRate = measuredMaxHeartRate,
        restingHeartRate = restingHeartRate,
        lowerBoundMaxHRPercent = null,
        upperBoundMaxHRPercent = null,
        bottomPositioned = true,
        sourceOverride = state.heartRateSource?.toHeartRateSource(),
        // Pass the freeform source's localized label instead of the shared enum's fallback.
        sourceLabelOverride = state.heartRateSource?.let { stringResource(it.chartSourceLabelRes()) },
        onCycleSource = onCycleSource,
    )
}

@Composable
internal fun FreeformRecordingPreparation(heartRateStatusText: String?) {
    FullScreenLoadingIndicator(text = stringResource(R.string.freeform_recording_preparing)) {
        if (heartRateStatusText != null) {
            Text(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 15.dp),
                text = heartRateStatusText,
                style = if (LocalDensity.current.fontScale > 1.1f) {
                    MaterialTheme.typography.bodyExtraSmall
                } else {
                    MaterialTheme.typography.bodySmall
                },
                textAlign = TextAlign.Center,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
    }
}

/**
 * Same exercise-page top bar readout: battery and the live clock from the shared components used
 * by [com.gabstra.myworkoutassistant.composables.WorkoutStateHeader]'s default display mode. It
 * carries no workout-specific state, so it stays valid while the service records freeform data.
 */
@Composable
internal fun FreeformRecordingTopBar(extraHeaderSpace: Dp, extraTopPadding: Dp, modifier: Modifier = Modifier) {
    Box(
        modifier = modifier
            .fillMaxWidth()
            .height(WorkoutPagerHeaderReservedHeight + extraHeaderSpace),
        contentAlignment = Alignment.TopCenter,
    ) {
        // Keep system font scaling. The measured clock's top-right corner sat outside the round
        // chord at the old 7.5dp offset; 14.5dp lands the glyph inside the chord while staying
        // above the page's 36.5dp first-row start.
        Row(
            modifier = Modifier.padding(
                top = WorkoutPagerLayoutTokens.WorkoutHeaderTopPadding + 7.dp + extraTopPadding,
            ),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(5.dp),
        ) {
            CurrentBattery()
            CurrentTime()
        }
    }
}

internal fun freeformHorizontalPageCount(status: FreeformRecordingStatus): Int =
    if (status == FreeformRecordingStatus.RECORDING) {
        FreeformHorizontalPage.entries.size
    } else {
        FreeformHorizontalPage.STOPWATCH.ordinal
    }

/**
 * The recording page always hosts the exercise-style heart-rate ring while heart rate is part of
 * the session, including disconnected/preparing states. Preparation and control pages never use
 * this gate because they do not compose the ring at all.
 */
internal fun showsFreeformHeartRateOverlay(
    status: FreeformRecordingStatus,
    heartRateSelected: Boolean,
): Boolean = status == FreeformRecordingStatus.RECORDING && heartRateSelected

/**
 * The service retains the last sampled BPM after a link drops. Only a streaming selected source
 * with a running collector may display that number; otherwise the ring renders its disconnected
 * state instead of a stale reading.
 */
internal fun selectedFreeformHeartRateBpm(
    bpm: Int?,
    status: FreeformHeartRateStatus,
    collecting: Boolean,
): Int? = bpm?.takeIf {
    status == FreeformHeartRateStatus.STREAMING && collecting
}

internal fun nextStreamingFreeformSource(state: FreeformRecordingState): FreeformHeartRateSource? {
    val available = FreeformHeartRateSource.entries.filter { source ->
        source in state.heartRateSources && state.heartRateSourceStates[source]?.let {
            it.collecting && it.status == FreeformHeartRateStatus.STREAMING
        } == true
    }
    if (available.isEmpty()) return null
    val next = available[(available.indexOf(state.heartRateSource) + 1) % available.size]
    return next.takeUnless { it == state.heartRateSource }
}

/** Localized source label; the exhaustive match keeps every enum value mapped to its own string. */
internal fun FreeformHeartRateSource.sourceLabelRes(): Int = when (this) {
    FreeformHeartRateSource.WATCH_SENSOR ->
        R.string.wear_freeform_heart_rate_source_watch
    FreeformHeartRateSource.POLAR_BLE ->
        R.string.wear_freeform_heart_rate_source_polar
    FreeformHeartRateSource.WHOOP_BLE ->
        R.string.wear_freeform_heart_rate_source_whoop
}

/**
 * Compact label for the live indicator. Status messages use the longer device-oriented
 * [sourceLabelRes], but the third-tap readout must stay legible on a round watch, so the watch
 * sensor keeps its short "Sensor" label.
 */
internal fun FreeformHeartRateSource.chartSourceLabelRes(): Int = when (this) {
    FreeformHeartRateSource.WATCH_SENSOR ->
        R.string.chart_hr_source_sensor
    FreeformHeartRateSource.POLAR_BLE ->
        R.string.wear_freeform_heart_rate_source_polar
    FreeformHeartRateSource.WHOOP_BLE ->
        R.string.wear_freeform_heart_rate_source_whoop
}

private fun FreeformRecordingState.titleRes(): Int = when (status) {
    FreeformRecordingStatus.IDLE -> R.string.freeform_recording_idle_title
    FreeformRecordingStatus.STARTING -> R.string.freeform_recording_starting
    FreeformRecordingStatus.RECORDING -> R.string.freeform_recording_title
    FreeformRecordingStatus.STOPPING -> R.string.freeform_recording_saving
    FreeformRecordingStatus.SAVED -> if (failure == FreeformRecordingFailure.INTERRUPTED) {
        R.string.freeform_recording_interrupted_title
    } else {
        R.string.freeform_recording_saved_title
    }
    FreeformRecordingStatus.FAILED -> when (failure) {
        FreeformRecordingFailure.NO_SAMPLES -> R.string.freeform_recording_no_samples_title
        FreeformRecordingFailure.INTERRUPTED -> R.string.freeform_recording_interrupted_title
        FreeformRecordingFailure.STOP_FAILED -> R.string.freeform_recording_stop_failed_title
        else -> R.string.freeform_recording_failed_title
    }
}

// Reserve just enough additional space for the larger bottom-positioned heart-rate readout;
// the shared pager inset supplies the rest of the clearance below the scrolling content.
private val FreeformHeartRateReadoutInset = 27.dp

// Clearance kept below status pages that do not compose the heart-rate ring: enough for the pager
// indicator, but small enough that a failed-stop retry pill stays above the fold on the 40 mm
// display instead of leaving ~40 dp of dead space and being sliced horizontally.
private val FreeformStatusPageBottomInset = 16.dp

// Below this measured full-screen height the status page uses one row for its action pills and a
// slightly smaller title role, so no control is clipped to a sliver on the compact round display.
// With the inset above, a 40 mm page keeps ~149 dp between the pager header and bottom edge (44 mm
// ~191 dp).
private val FreeformCompactStatusViewportHeight = 220.dp

/**
 * A recording can be discarded only once capture exists and no other terminal transition is
 * already running. STARTING must finish, and STOPPING already owns the session.
 */
private fun FreeformRecordingState.canDiscardRecording(): Boolean =
    status == FreeformRecordingStatus.RECORDING ||
        (status == FreeformRecordingStatus.FAILED &&
            failure == FreeformRecordingFailure.STOP_FAILED)

private fun FreeformRecordingState.messageRes(): Int? = when (failure) {
    FreeformRecordingFailure.NO_SENSORS_SELECTED ->
        R.string.freeform_recording_no_sensors_selected
    FreeformRecordingFailure.SENSORS_UNAVAILABLE ->
        R.string.freeform_recording_sensors_unavailable
    FreeformRecordingFailure.PERMISSION_REQUIRED ->
        R.string.freeform_recording_permission_required
    FreeformRecordingFailure.NO_SAMPLES ->
        R.string.freeform_recording_no_samples
    FreeformRecordingFailure.LOW_STORAGE -> R.string.freeform_recording_failed_storage
    FreeformRecordingFailure.START_FAILED -> R.string.freeform_recording_failed_generic
    FreeformRecordingFailure.STOP_FAILED -> R.string.freeform_recording_stop_failed
    FreeformRecordingFailure.INTERRUPTED -> if (status == FreeformRecordingStatus.SAVED) {
        R.string.freeform_recording_interrupted_message
    } else {
        R.string.freeform_recording_interrupted_unsaved_message
    }
    null -> if (status == FreeformRecordingStatus.SAVED) {
        R.string.freeform_recording_saved_message
    } else {
        null
    }
}
