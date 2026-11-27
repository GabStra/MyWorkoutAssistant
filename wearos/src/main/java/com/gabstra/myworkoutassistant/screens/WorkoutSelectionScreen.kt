package com.gabstra.myworkoutassistant.screens

import android.Manifest
import android.app.Activity
import android.app.AlarmManager
import android.app.NotificationManager
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.provider.Settings
import android.widget.Toast
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.State
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import androidx.core.net.toUri
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.repeatOnLifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.navigation.NavController
import androidx.wear.compose.foundation.lazy.TransformingLazyColumn
import androidx.wear.compose.foundation.lazy.TransformingLazyColumnState
import androidx.wear.compose.foundation.lazy.items
import androidx.wear.compose.foundation.lazy.rememberTransformingLazyColumnState
import androidx.wear.compose.material3.ListHeader
import androidx.wear.compose.material3.MaterialTheme
import androidx.wear.compose.material3.OpenOnPhoneDialog
import androidx.wear.compose.material3.OpenOnPhoneDialogDefaults
import androidx.wear.compose.material3.ScreenScaffold
import androidx.wear.compose.material3.ScrollIndicator
import androidx.wear.compose.material3.ScrollIndicatorDefaults
import androidx.wear.compose.material3.SurfaceTransformation
import androidx.wear.compose.material3.Text
import androidx.wear.compose.material3.lazy.ResponsiveTransformationSpec
import androidx.wear.compose.material3.lazy.TransformationVariableSpec
import androidx.wear.compose.material3.lazy.rememberTransformationSpec
import androidx.wear.compose.material3.lazy.transformedHeight
import androidx.wear.compose.material3.openOnPhoneDialogCurvedText
import com.gabstra.myworkoutassistant.composables.ButtonWithText
import com.gabstra.myworkoutassistant.composables.PermissionRequestDialog
import com.gabstra.myworkoutassistant.composables.WearPrimaryButton
import com.gabstra.myworkoutassistant.composables.WearTonalButton
import com.gabstra.myworkoutassistant.composables.CustomDialogYesOnLongPress
import com.gabstra.myworkoutassistant.composables.rememberWearCoroutineScope
import com.gabstra.myworkoutassistant.composables.workoutPermissionMessage
import com.gabstra.myworkoutassistant.data.AppViewModel
import com.gabstra.myworkoutassistant.data.HapticsViewModel
import com.gabstra.myworkoutassistant.data.Screen
import com.gabstra.myworkoutassistant.data.hasRecordableFreeformSensors
import com.gabstra.myworkoutassistant.data.openSettingsOnPhoneApp
import com.gabstra.myworkoutassistant.repository.MotionSensorRepository
import com.gabstra.myworkoutassistant.services.FreeformRecordingService
import com.gabstra.myworkoutassistant.services.FreeformRecordingStatus
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.shared.MediumDarkGray
import com.gabstra.myworkoutassistant.shared.Workout
import com.gabstra.myworkoutassistant.shared.WorkoutHistory
import com.gabstra.myworkoutassistant.shared.WorkoutPlan
import com.gabstra.myworkoutassistant.shared.getVersionName
import com.gabstra.myworkoutassistant.shared.isReservedWorkoutPlanName
import com.gabstra.myworkoutassistant.shared.motion.MotionSensorType
import com.gabstra.myworkoutassistant.shared.workout.presentation.resolveRecurringPrescriptionProgress
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Rest
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Superset
import com.gabstra.myworkoutassistant.shared.workout.session.WorkoutExecutableSets
import com.gabstra.myworkoutassistant.shared.workout.presentation.orderWorkoutsForPresentation
import com.google.android.gms.wearable.DataClient
import com.google.android.horologist.annotations.ExperimentalHorologistApi
import com.google.android.horologist.datalayer.watch.WearDataLayerAppHelper
import kotlinx.coroutines.launch
import kotlinx.coroutines.awaitCancellation
import java.util.Calendar
import java.util.UUID

private fun Workout.hasEnabledExerciseWithSet(): Boolean {
    // Workout must be active
    if (!isActive) return false

    return workoutComponents.any { component ->
        when (component) {
            is Exercise -> WorkoutExecutableSets.hasExecutableWorkSet(component)
            is Rest -> component.enabled
            is Superset -> component.enabled &&
                component.exercises.any(WorkoutExecutableSets::hasExecutableWorkSet)
        }
    }
}

/**
 * Verifies the system prompt result and the live grant state for every permission the home
 * freeform flow requested. Requiring both prevents a stale or missing callback entry from
 * starting a service whose selected source was actually denied.
 */
private fun areAllPermissionsGranted(
    context: Context,
    requestedPermissions: List<String>,
    systemGrants: Map<String, Boolean>,
): Boolean =
    requestedPermissions.isNotEmpty() &&
        requestedPermissions.all { permission ->
            // The map may omit an already-granted permission on some implementations; an
            // explicit false is a denial, while the live check guards every entry.
            systemGrants[permission] != false &&
                ContextCompat.checkSelfPermission(
                    context,
                    permission,
                ) == PackageManager.PERMISSION_GRANTED
        }

internal data class WorkoutPlanSection(
    val plan: WorkoutPlan?,
    val workouts: List<Workout>,
)

/**
 * Builds the workout-selection sections.
 *
 * Plans are optional groupings: workouts whose plan is missing or named like the legacy
 * "Unassigned" sentinel are rendered as a single headerless section after the real plans. Reserved
 * plan names are normalized before visibility filtering, so their workouts are treated as ungrouped
 * even if the legacy placeholder plan itself was hidden. Workouts owned by a hidden real plan stay
 * hidden.
 * When [visibleWorkoutIds] is non-null, only the workouts it names are shown; an empty collection
 * therefore hides every workout rather than showing all of them. Null keeps the legacy default of
 * showing every workout that passes the plan filter.
 * When [showWorkoutsWithoutPlan] is false, that ungrouped section is omitted; workouts owned by a
 * hidden real plan remain hidden regardless.
 */
internal fun buildWorkoutSelectionSections(
    workouts: List<Workout>,
    plans: List<WorkoutPlan>,
    visiblePlanIds: Collection<UUID>?,
    visibleWorkoutIds: Collection<UUID>? = null,
    showWorkoutsWithoutPlan: Boolean = true,
): List<WorkoutPlanSection> {
    val allPlanById = plans.associateBy { it.id }
    val visiblePlans = plans.filter { plan ->
        !isReservedWorkoutPlanName(plan.name) &&
            (visiblePlanIds == null || plan.id in visiblePlanIds)
    }
    val grouped = linkedMapOf<WorkoutPlan?, MutableList<Workout>>()
    visiblePlans.forEach { plan -> grouped[plan] = mutableListOf() }
    grouped[null] = mutableListOf()

    workouts.forEach { workout ->
        if (visibleWorkoutIds != null && workout.id !in visibleWorkoutIds) {
            return@forEach
        }
        val assignedPlanId = workout.workoutPlanId
        val assignedPlan = assignedPlanId?.let(allPlanById::get)
        val sectionPlan = assignedPlan?.takeUnless { isReservedWorkoutPlanName(it.name) }
        if (sectionPlan != null && visiblePlanIds != null && sectionPlan.id !in visiblePlanIds) {
            return@forEach
        }
        grouped.getOrPut(sectionPlan) { mutableListOf() }.add(workout)
    }

    return grouped
        .filterValues { it.isNotEmpty() }
        .filterKeys { plan -> showWorkoutsWithoutPlan || plan != null }
        .map { (plan, sectionWorkouts) ->
            WorkoutPlanSection(
                plan = plan,
                workouts = sectionWorkouts.sortedBy { it.order },
            )
        }
        .sortedWith(
            compareBy<WorkoutPlanSection>(
                { it.plan == null },
                { it.plan?.order ?: Int.MAX_VALUE },
            )
        )
}

@OptIn(ExperimentalFoundationApi::class)
@Composable
fun WorkoutListItem(
    modifier: Modifier,
    workout: Workout,
    onItemClick: () -> Unit,
    transformation: SurfaceTransformation,
) {
    ButtonWithText(
        modifier = modifier,
        transformation = transformation,
        text = workout.name,
        onClick = { onItemClick() }
    )
}

@Composable
fun rememberNotificationPermissionState(): State<Boolean> {
    val context = LocalContext.current
    val lifecycleOwner = LocalLifecycleOwner.current

    // Create mutable state to track permission status
    val permissionState = remember {
        mutableStateOf(
            ContextCompat.checkSelfPermission(
                context,
                Manifest.permission.POST_NOTIFICATIONS
            ) == PackageManager.PERMISSION_GRANTED
        )
    }

    // Update permission state when lifecycle resumes
    DisposableEffect(lifecycleOwner) {
        val observer = LifecycleEventObserver { _, event ->
            if (event == Lifecycle.Event.ON_RESUME) {
                permissionState.value = ContextCompat.checkSelfPermission(
                    context,
                    Manifest.permission.POST_NOTIFICATIONS
                ) == PackageManager.PERMISSION_GRANTED
            }
        }

        lifecycleOwner.lifecycle.addObserver(observer)
        onDispose {
            lifecycleOwner.lifecycle.removeObserver(observer)
        }
    }

    return permissionState
}

@Composable
fun NotificationPermissionHandler(content: @Composable (Boolean, () -> Unit) -> Unit) {
    val context = LocalContext.current
    val permissionState = rememberNotificationPermissionState().value

    val permissionLauncher = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.RequestPermission()
    ) { isGranted ->
        // This will be called when the user responds to the permission dialog
        // The state will be updated on the next lifecycle resume
    }

    val requestPermission = {
        permissionLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
    }

    content(permissionState, requestPermission)
}

@Composable
fun rememberCanScheduleExactAlarmsState(context: Context): State<Boolean> {
    val alarmManager = context.getSystemService(Context.ALARM_SERVICE) as AlarmManager
    val lifecycleOwner = LocalLifecycleOwner.current
    val canScheduleState = remember { mutableStateOf(alarmManager.canScheduleExactAlarms()) }

    DisposableEffect(lifecycleOwner) {
        val observer = LifecycleEventObserver { _, event ->
            if (event == Lifecycle.Event.ON_RESUME) {
                canScheduleState.value = alarmManager.canScheduleExactAlarms()
            }
        }

        lifecycleOwner.lifecycle.addObserver(observer)

        onDispose {
            lifecycleOwner.lifecycle.removeObserver(observer)
        }
    }

    return canScheduleState
}

@Composable
fun rememberCanUseFullScreenIntentState(context: Context): State<Boolean> {
    val notificationManager = context.getSystemService(NotificationManager::class.java)
    val lifecycleOwner = LocalLifecycleOwner.current
    val permissionState = remember {
        mutableStateOf(notificationManager.canUseFullScreenIntent())
    }

    DisposableEffect(lifecycleOwner) {
        val observer = LifecycleEventObserver { _, event ->
            if (event == Lifecycle.Event.ON_RESUME) {
                permissionState.value = notificationManager.canUseFullScreenIntent()
            }
        }
        lifecycleOwner.lifecycle.addObserver(observer)
        onDispose { lifecycleOwner.lifecycle.removeObserver(observer) }
    }

    return permissionState
}

@OptIn(ExperimentalHorologistApi::class, ExperimentalFoundationApi::class)
@Composable
fun WorkoutSelectionScreen(
    alarmManager: AlarmManager,
    dataClient: DataClient,
    navController: NavController,
    viewModel: AppViewModel,
    hapticsViewModel: HapticsViewModel,
    appHelper: WearDataLayerAppHelper,
) {
    val context = LocalContext.current
    var showSettings by remember { mutableStateOf(false) }

    // Handle back button press to close the app
    BackHandler(enabled = !showSettings) {
        (context as? Activity)?.finish()
    }
    
    val workouts by viewModel.workouts.collectAsState()
    val motionCaptureState by viewModel.motionCaptureUiState.collectAsState()
    val freeformRecordingState by viewModel.freeformRecordingUiState.collectAsState()
    var completedWorkoutHistories by remember(viewModel) { mutableStateOf<List<WorkoutHistory>?>(null) }
    val lifecycleOwner = LocalLifecycleOwner.current
    LaunchedEffect(viewModel, lifecycleOwner, workouts) {
        lifecycleOwner.lifecycle.repeatOnLifecycle(Lifecycle.State.RESUMED) {
            completedWorkoutHistories = null
            completedWorkoutHistories = viewModel.getCompletedWorkoutHistoriesForCurrentProfile()
            awaitCancellation()
        }
    }
    
    // A profile can limit which plans this watch offers as workouts to do.
    val visiblePlanIds = viewModel.workoutStore.visibleWorkoutPlanIds
    // The phone can also limit individual workouts; null means every workout.
    val visibleWorkoutIds = viewModel.workoutStore.visibleWorkoutIds

    // Plans are optional groupings; plan-less and legacy reserved-plan workouts form one
    // trailing headerless section.
    val workoutSections = remember(
        workouts,
        viewModel.workoutStore.workoutPlans,
        visiblePlanIds,
        visibleWorkoutIds,
    ) {
        buildWorkoutSelectionSections(
            workouts = workouts.filter { it.hasEnabledExerciseWithSet() },
            plans = viewModel.workoutStore.workoutPlans,
            visiblePlanIds = visiblePlanIds,
            visibleWorkoutIds = visibleWorkoutIds,
        )
    }
    val currentYear = remember { Calendar.getInstance().get(Calendar.YEAR) }

    val userAge by viewModel.userAge
    val versionName = getVersionName(context);

    val canScheduleExactAlarms by rememberCanScheduleExactAlarmsState(context)
    val canUseFullScreenIntent by rememberCanUseFullScreenIntentState(context)

    // Freeform capture accepts any supported motion-sensor subset, not just the workout core
    // trio. Base the entry on hardware support so an empty or partial selection still lets the
    // user open the flow and configure it (or see why it cannot start).
    val availableFreeformSensors = remember(context, viewModel.workoutStore.externalHeartRateConfigs) {
        val sensors = MotionSensorRepository(context).availableSensors()
        // Samsung Health heart rate is not in the public sensor inventory, but it is a recordable
        // freeform source (the recording service owns it). Include it so a heart-rate-only
        // selection still exposes the freeform entry on Samsung-only watches.
        if (FreeformRecordingService.isHeartRateAvailable(context, viewModel.workoutStore)) {
            sensors + MotionSensorType.HEART_RATE
        } else {
            sensors
        }
    }
    val hasRecordableFreeformSensor = remember(availableFreeformSensors) {
        // Feed the hardware inventory through the shared plan helper so unsupported types
        // (step counter) do not count as a recordable freeform sensor.
        hasRecordableFreeformSensors(
            selectedSensors = availableFreeformSensors,
            availableSensors = availableFreeformSensors,
        )
    }
    val showFreeformEntry = freeformRecordingState.isActive || (
        hasRecordableFreeformSensor &&
            !motionCaptureState.isCapturing &&
            motionCaptureState.activeSessionId == null &&
            freeformRecordingState.status != FreeformRecordingStatus.STARTING
        )

    var showClearData by remember { mutableStateOf(false) }
    var showOpenOnPhoneDialog by remember { mutableStateOf(false) }
    var showFreeformStartConfirmation by remember { mutableStateOf(false) }
    var showFreeformPermissionDialog by remember { mutableStateOf(false) }
    var freeformPermissionsToRequest by remember { mutableStateOf(emptyList<String>()) }
    // Only these gate the start; the request list may also contain the optional step permission.
    var freeformMandatoryPermissionsToRequest by remember { mutableStateOf(emptyList<String>()) }
    var startFreeformAfterPermissions by remember { mutableStateOf(false) }
    var reminderSettingsRationale by remember { mutableStateOf<Pair<Intent, String>?>(null) }
    val scope = rememberWearCoroutineScope()

    // The service helper mirrors the exact start gate: the normal workout permissions plus the
    // union of every enabled heart-rate source. A denied source therefore blocks the start
    // instead of letting only the live-indicator source through.
    fun currentFreeformMissingPermissions(): List<String> =
        FreeformRecordingService.missingFreeformStartPermissions(context)

    // Everything worth asking for at start, including the optional step permission used for
    // moving pace. Only the mandatory list above gates recording, so denying the optional
    // permission still records GPS distance with an unavailable moving pace.
    fun currentFreeformPermissionRequest(): List<String> =
        FreeformRecordingService.missingFreeformStartPermissionRequest(context)

    fun openFreeformRecording(): Boolean {
        viewModel.startFreeformRecording()
        // startFreeformRecording is an asynchronous service request but publishes STARTING
        // synchronously when it accepts the start. Treat a non-active state as a rejection so
        // the recording page is not opened without an owned session.
        if (!viewModel.freeformRecordingUiState.value.isActive) {
            Toast.makeText(
                context,
                context.getString(R.string.freeform_recording_failed_generic),
                Toast.LENGTH_SHORT,
            ).show()
            return false
        }
        navController.navigate(Screen.FreeformRecording.route)
        return true
    }

    fun requestFreeformPermissionsOrStart() {
        hapticsViewModel.doGentleVibration()
        val missingMandatory = currentFreeformMissingPermissions()
        val missingPermissions = currentFreeformPermissionRequest()
        if (missingPermissions.isEmpty()) {
            openFreeformRecording()
        } else {
            freeformPermissionsToRequest = missingPermissions
            freeformMandatoryPermissionsToRequest = missingMandatory
            // The service must not start before the permission request has returned.
            startFreeformAfterPermissions = true
            showFreeformPermissionDialog = true
        }
    }

    val freeformPermissionLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestMultiplePermissions()
    ) { grantResults ->
        val mandatoryRequested = freeformMandatoryPermissionsToRequest
        val startWasPending = startFreeformAfterPermissions
        showFreeformPermissionDialog = false
        freeformPermissionsToRequest = emptyList()
        freeformMandatoryPermissionsToRequest = emptyList()
        startFreeformAfterPermissions = false
        if (startWasPending) {
            // A denial must never reach the service: heart-rate-only sessions would fail after
            // navigation, and mixed sessions would silently record without the selected HR source.
            // The optional movement permission is only requested, never required, so a denial of
            // it must not block the recording.
            val mandatoryGranted = mandatoryRequested.isEmpty() ||
                areAllPermissionsGranted(
                    context = context,
                    requestedPermissions = mandatoryRequested,
                    systemGrants = grantResults,
                )
            val stillMissing = currentFreeformMissingPermissions()
            if (mandatoryGranted && stillMissing.isEmpty()) {
                openFreeformRecording()
            } else {
                Toast.makeText(
                    context,
                    context.getString(R.string.freeform_recording_failed_generic),
                    Toast.LENGTH_SHORT,
                ).show()
            }
        }
    }

    LaunchedEffect(showOpenOnPhoneDialog) {
        if (showOpenOnPhoneDialog) {
            viewModel.setDimming(false)
            viewModel.lightScreenUp()
        } else {
            viewModel.reEvaluateDimmingForCurrentState()
        }
    }

    LaunchedEffect(showSettings) {
        if (showSettings) {
            viewModel.setDimming(false)
        } else {
            viewModel.reEvaluateDimmingForCurrentState()
        }
    }

    reminderSettingsRationale?.let { (intent, message) ->
        PermissionRequestDialog(
            title = stringResource(R.string.wear_workout_reminders),
            message = message,
            continueLabel = stringResource(R.string.wear_open_settings),
            onContinue = {
                reminderSettingsRationale = null
                context.startActivity(intent)
            },
            onDismiss = { reminderSettingsRationale = null },
        )
    }

    if (showFreeformPermissionDialog) {
        PermissionRequestDialog(
            title = stringResource(R.string.wear_workout_permissions),
            message = workoutPermissionMessage(freeformPermissionsToRequest),
            onContinue = {
                val permissions = freeformPermissionsToRequest
                showFreeformPermissionDialog = false
                if (permissions.isEmpty()) {
                    startFreeformAfterPermissions = false
                } else {
                    runCatching {
                        freeformPermissionLauncher.launch(permissions.toTypedArray())
                    }.onFailure {
                        freeformPermissionsToRequest = emptyList()
                        startFreeformAfterPermissions = false
                        Toast.makeText(
                            context,
                            context.getString(R.string.freeform_recording_failed_generic),
                            Toast.LENGTH_SHORT,
                        ).show()
                    }
                }
            },
            onDismiss = {
                showFreeformPermissionDialog = false
                freeformPermissionsToRequest = emptyList()
                freeformMandatoryPermissionsToRequest = emptyList()
                val startWasPending = startFreeformAfterPermissions
                startFreeformAfterPermissions = false
                // "Not now" cancels only a start that is still missing a mandatory permission.
                // If the dialog only asked for the optional step permission, record anyway with
                // an unavailable moving pace instead of dropping the user's start request.
                if (startWasPending && currentFreeformMissingPermissions().isEmpty()) {
                    openFreeformRecording()
                }
            },
        )
    }

    Box {
        WorkoutSelectionContent(
            workoutSections = workoutSections,
            completedWorkoutHistories = completedWorkoutHistories,
            userAge = userAge,
            currentYear = currentYear,
            canScheduleExactAlarms = canScheduleExactAlarms,
            canUseFullScreenIntent = canUseFullScreenIntent,
            isPhoneConnectedAndHasApp = viewModel.isPhoneConnectedAndHasApp,
            showFreeformEntry = showFreeformEntry,
            onVersionLongClick = {
                hapticsViewModel.doHardVibration()
                Toast
                    .makeText(
                        context,
                        context.getString(R.string.wear_app_version_fmt, versionName),
                        Toast.LENGTH_LONG
                    )
                    .show()
            },
            onOpenReminderSettings = {
                hapticsViewModel.doGentleVibration()
                reminderSettingsRationale = Intent(
                    Settings.ACTION_REQUEST_SCHEDULE_EXACT_ALARM,
                    "package:${context.packageName}".toUri(),
                ) to context.getString(R.string.wear_exact_alarms_rationale)
            },
            onOpenFullScreenSettings = {
                hapticsViewModel.doGentleVibration()
                reminderSettingsRationale = Intent(
                    Settings.ACTION_MANAGE_APP_USE_FULL_SCREEN_INTENT,
                ).setData("package:${context.packageName}".toUri()) to
                    context.getString(R.string.wear_full_screen_alarms_rationale)
            },
            onOpenPhoneApp = {
                hapticsViewModel.doGentleVibration()
                showOpenOnPhoneDialog = true
                scope.launch {
                    openSettingsOnPhoneApp(
                        context,
                        dataClient,
                        viewModel.phoneNode!!,
                        appHelper
                    )
                }
            },
            onWorkoutClick = { workoutId ->
                hapticsViewModel.doGentleVibration()
                navController.navigate(Screen.WorkoutDetail.route)
                viewModel.setSelectedWorkoutId(workoutId)
            },
            onFreeformClick = {
                hapticsViewModel.doGentleVibration()
                // Reopen a live recording directly. Starting a new one is gated
                // by an explicit hold-to-confirm dialog so a stray tap cannot
                // begin sensor preparation.
                if (viewModel.freeformRecordingUiState.value.isActive) {
                    navController.navigate(Screen.FreeformRecording.route)
                } else {
                    showFreeformStartConfirmation = true
                }
            },
            onSettingsClick = {
                hapticsViewModel.doGentleVibration()
                showSettings = true
            },
        )

        val text = OpenOnPhoneDialogDefaults.text
        val style = OpenOnPhoneDialogDefaults.curvedTextStyle

        OpenOnPhoneDialog(
            visible = showOpenOnPhoneDialog,
            onDismissRequest = { showOpenOnPhoneDialog = false },
            curvedText = { openOnPhoneDialogCurvedText(text = text, style = style) },
        )

        CustomDialogYesOnLongPress(
            show = showClearData,
            title = stringResource(R.string.wear_clear_local_data),
            message = stringResource(R.string.wear_clear_local_data_message),
            handleYesClick = {
                hapticsViewModel.doGentleVibration()
                viewModel.resetAll()
                Toast
                    .makeText(
                        context,
                        context.getString(R.string.wear_all_data_reset),
                        Toast.LENGTH_SHORT
                    )
                    .show()
                showClearData = false
            },
            handleNoClick = {
                showClearData = false
                hapticsViewModel.doGentleVibration()
            },
            closeTimerInMillis = 5000,
            handleOnAutomaticClose = {
                showClearData = false
            },
            onVisibilityChange = { isVisible ->
                if (isVisible) {
                    viewModel.setDimming(false)
                } else {
                    viewModel.reEvaluateDimmingForCurrentState()
                }
            }
        )

        CustomDialogYesOnLongPress(
            show = showFreeformStartConfirmation,
            title = stringResource(R.string.freeform_recording_start),
            message = stringResource(R.string.freeform_capture_record),
            handleYesClick = {
                showFreeformStartConfirmation = false
                requestFreeformPermissionsOrStart()
            },
            handleNoClick = {
                showFreeformStartConfirmation = false
                hapticsViewModel.doGentleVibration()
            },
            closeTimerInMillis = 5000,
            handleOnAutomaticClose = {
                showFreeformStartConfirmation = false
            },
            onVisibilityChange = { isVisible ->
                if (isVisible) {
                    viewModel.setDimming(false)
                } else {
                    viewModel.reEvaluateDimmingForCurrentState()
                }
            }
        )

        if (showSettings) {
            WearSettingsDialog(
                onProfileSelectorClick = {
                    hapticsViewModel.doGentleVibration()
                },
                onClearLocalData = {
                    showSettings = false
                    showClearData = true
                    hapticsViewModel.doHardVibrationTwice()
                },
                onDismiss = { showSettings = false },
            )
        }
    }
}

@OptIn(ExperimentalFoundationApi::class)
@Composable
internal fun WorkoutSelectionContent(
    workoutSections: List<WorkoutPlanSection>,
    completedWorkoutHistories: List<WorkoutHistory>?,
    userAge: Int,
    currentYear: Int,
    canScheduleExactAlarms: Boolean,
    canUseFullScreenIntent: Boolean,
    isPhoneConnectedAndHasApp: Boolean,
    showFreeformEntry: Boolean,
    onVersionLongClick: () -> Unit,
    onOpenReminderSettings: () -> Unit,
    onOpenFullScreenSettings: () -> Unit,
    onOpenPhoneApp: () -> Unit,
    onWorkoutClick: (UUID) -> Unit,
    onFreeformClick: () -> Unit,
    onSettingsClick: () -> Unit,
) {
    val state: TransformingLazyColumnState = rememberTransformingLazyColumnState()
    val spec = rememberTransformationSpec(
        ResponsiveTransformationSpec.smallScreen(
            containerAlpha = TransformationVariableSpec(1f),
            contentAlpha = TransformationVariableSpec(1f),
            scale = TransformationVariableSpec(0.75f)
        ),
        ResponsiveTransformationSpec.largeScreen(
            containerAlpha = TransformationVariableSpec(1f),
            contentAlpha = TransformationVariableSpec(1f),
            scale = TransformationVariableSpec(0.6f)
        )
    )
    ScreenScaffold(
        scrollState = state,
        scrollIndicator = {
            ScrollIndicator(
                state = state,
                colors = ScrollIndicatorDefaults.colors(
                    indicatorColor = MaterialTheme.colorScheme.onBackground,
                    trackColor = MediumDarkGray
                )
            )
        }
    ) { contentPadding ->
        Box {
            TransformingLazyColumn(
                contentPadding = contentPadding,
                state = state
            ) {
                item {
                    ListHeader(
                        modifier = Modifier
                            .transformedHeight(this, spec),
                        // The screen title is not a section header: drop most of the default
                        // bottom padding so the first plan header does not add a second
                        // header's top padding and leave an oversized blank band.
                        contentPadding = PaddingValues(
                            start = 14.dp,
                            end = 14.dp,
                            top = 16.dp,
                            bottom = 4.dp,
                        ),
                        transformation = SurfaceTransformation(spec),
                    ) {
                        Row(
                            modifier = Modifier
                                .combinedClickable(
                                    onClick = {},
                                    onLongClick = onVersionLongClick
                                ),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.Center
                        ) {
                            Text(
                                text = stringResource(R.string.app_name),
                                textAlign = TextAlign.Center,
                                style = MaterialTheme.typography.titleLarge,
                                color = MaterialTheme.colorScheme.onBackground
                            )
                        }
                    }
                }

                if (!canScheduleExactAlarms) {
                    item {
                        Text(
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(vertical = 5.dp)
                                .transformedHeight(this, spec)
                                .animateItem(),
                            text = stringResource(R.string.wear_turn_on_reminders_hint),
                            textAlign = TextAlign.Center,
                            style = MaterialTheme.typography.bodySmall.copy(fontWeight = FontWeight.Normal),
                            color = MaterialTheme.colorScheme.onSurfaceVariant
                        )
                    }
                    item {
                        Spacer(modifier = Modifier.height(5.dp))
                    }
                    item {
                        WearPrimaryButton(
                            modifier = Modifier
                                .transformedHeight(this, spec)
                                .animateItem(),
                            transformation = SurfaceTransformation(spec),
                            text = stringResource(R.string.wear_open_reminder_settings),
                            onClick = onOpenReminderSettings
                        )
                    }
                }

                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE && !canUseFullScreenIntent) {
                    item {
                        Text(
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(vertical = 5.dp)
                                .transformedHeight(this, spec)
                                .animateItem(),
                            text = stringResource(R.string.wear_allow_full_screen_hint),
                            textAlign = TextAlign.Center,
                            style = MaterialTheme.typography.bodySmall.copy(fontWeight = FontWeight.Normal),
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    }
                    item {
                        WearPrimaryButton(
                            modifier = Modifier.transformedHeight(this, spec).animateItem(),
                            transformation = SurfaceTransformation(spec),
                            text = stringResource(R.string.wear_open_alarm_display_settings),
                            onClick = onOpenFullScreenSettings,
                        )
                    }
                }

                if (userAge == currentYear) {
                    item {
                        Box(
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(vertical = 5.dp)
                                .transformedHeight(this, spec)
                                .graphicsLayer { with(spec) { applyContainerTransformation(scrollProgress) } }
                        ) {
                            if (isPhoneConnectedAndHasApp) {
                                Text(
                                    modifier = Modifier
                                        .fillMaxWidth()
                                        .graphicsLayer { with(spec) { applyContentTransformation(scrollProgress) } },
                                    text = stringResource(R.string.wear_finish_setup_phone),
                                    textAlign = TextAlign.Center,
                                    style = MaterialTheme.typography.bodySmall.copy(fontWeight = FontWeight.Normal),
                                    color = MaterialTheme.colorScheme.onSurfaceVariant
                                )
                            } else {
                                Text(
                                    modifier = Modifier
                                        .fillMaxWidth()
                                        .graphicsLayer { with(spec) { applyContentTransformation(scrollProgress) } },
                                    text = stringResource(R.string.wear_open_phone_sync),
                                    textAlign = TextAlign.Center,
                                    style = MaterialTheme.typography.bodySmall.copy(fontWeight = FontWeight.Normal),
                                    color = MaterialTheme.colorScheme.onSurfaceVariant
                                )
                            }
                        }
                    }
                    if (isPhoneConnectedAndHasApp) {
                        item {
                            WearPrimaryButton(
                                modifier = Modifier
                                    .transformedHeight(this, spec)
                                    .animateItem(),
                                transformation = SurfaceTransformation(spec),
                                text = stringResource(R.string.wear_open_phone_app),
                                onClick = onOpenPhoneApp
                            )
                        }
                    }
                } else {
                    if (workoutSections.isEmpty()) {
                        item {
                            Box(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .transformedHeight(this, spec)
                                    .graphicsLayer { with(spec) { applyContainerTransformation(scrollProgress) } }
                            ) {
                                Text(
                                    modifier = Modifier
                                        .fillMaxWidth()
                                        .graphicsLayer { with(spec) { applyContentTransformation(scrollProgress) } },
                                    text = stringResource(R.string.wear_no_workouts),
                                    textAlign = TextAlign.Center,
                                    style = MaterialTheme.typography.bodySmall.copy(fontWeight = FontWeight.Normal),
                                    color = MaterialTheme.colorScheme.onSurfaceVariant
                                )
                            }
                        }
                    } else {
                        // Real plans get headers; the ungrouped section stays headerless.
                        workoutSections.forEachIndexed { index, section ->
                            val plan = section.plan
                            val planWorkouts = section.workouts
                            if (planWorkouts.isNotEmpty()) {
                                if (plan == null && workoutSections.getOrNull(index - 1)?.plan != null) {
                                    item {
                                        Spacer(modifier = Modifier.height(8.dp))
                                    }
                                }
                                if (plan != null) {
                                    item {
                                        ListHeader(
                                            modifier = Modifier
                                                .transformedHeight(this, spec),
                                            // First section sits just below the screen title;
                                            // keep the standard bottom gap but use a compact
                                            // top gap so the two headers do not stack their
                                            // full vertical padding.
                                            contentPadding = PaddingValues(
                                                start = 14.dp,
                                                end = 14.dp,
                                                top = 8.dp,
                                                bottom = 12.dp,
                                            ),
                                            transformation = SurfaceTransformation(spec),
                                        ) {
                                            Text(
                                                // Plan names are user-authored content; never translate them.
                                                text = plan.name,
                                                textAlign = TextAlign.Center,
                                                style = MaterialTheme.typography.titleMedium,
                                                color = MaterialTheme.colorScheme.onBackground
                                            )
                                        }
                                    }
                                }
                                
                                val orderedWorkouts = orderWorkoutsForPresentation(planWorkouts)
                                val progressBySession = completedWorkoutHistories?.let { histories ->
                                    resolveRecurringPrescriptionProgress(
                                        workouts = orderedWorkouts.filter { it.enabled && it.isActive },
                                        histories = histories,
                                    )
                                }.orEmpty()
                                val displayedWorkouts = orderWorkoutsForPresentation(
                                    orderedWorkouts.filter { it.recurringSessionId == null } +
                                        orderedWorkouts
                                            .filter { it.recurringSessionId != null }
                                            .distinctBy { it.recurringSessionId }
                                            .map { first ->
                                                val sessionId = first.recurringSessionId
                                                val progress = sessionId?.let(progressBySession::get)
                                                val representativeId = progress?.suggestedWorkoutId
                                                    ?: progress?.firstWorkoutId
                                                orderedWorkouts.firstOrNull { it.id == representativeId }
                                                    ?: orderedWorkouts.firstOrNull {
                                                        it.recurringSessionId == sessionId && it.enabled && it.isActive
                                                    }
                                                    ?: first
                                            },
                                )
                                // Workouts in this plan
                                items(
                                    items = displayedWorkouts,
                                    key = { workout -> workout.id }
                                ) { workout ->
                                    val openWorkoutCd = stringResource(R.string.wear_open_workout_cd, workout.name)
                                    WorkoutListItem(
                                        workout = workout,
                                        onItemClick = { onWorkoutClick(workout.id) },
                                        modifier = Modifier
                                            .semantics { contentDescription = openWorkoutCd }
                                            .fillMaxWidth()
                                            .transformedHeight(this, spec),
                                        transformation = SurfaceTransformation(spec)
                                    )
                                }
                            }
                        }
                    }
                }

                if (showFreeformEntry) {
                    item {
                        Spacer(modifier = Modifier.height(8.dp))
                    }
                    item {
                        // The entry text stays exactly the same while a recording is active; only
                        // the click behavior changes so it reopens the ongoing recording instead
                        // of starting another one.
                        WearTonalButton(
                            modifier = Modifier
                                .fillMaxWidth()
                                .transformedHeight(this, spec),
                            transformation = SurfaceTransformation(spec),
                            text = stringResource(R.string.freeform_capture_record),
                            onClick = onFreeformClick,
                        )
                    }
                }

                item {
                    Spacer(modifier = Modifier.height(12.dp))
                }
                item {
                    ButtonWithText(
                        modifier = Modifier
                            .transformedHeight(this, spec)
                            .animateItem(),
                        transformation = SurfaceTransformation(spec),
                        text = stringResource(R.string.wear_settings),
                        onClick = onSettingsClick
                    )
                }
            }
        }
    }
}
