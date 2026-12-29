package com.gabstra.myworkoutassistant.screens

import android.Manifest
import android.content.Context
import androidx.compose.foundation.layout.Box
import androidx.compose.ui.Alignment
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.res.stringResource
import androidx.wear.compose.foundation.pager.rememberPagerState
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.composables.CustomDialogYesOnLongPress
import com.gabstra.myworkoutassistant.composables.CustomHorizontalPager
import com.gabstra.myworkoutassistant.composables.PermissionRequestDialog
import com.gabstra.myworkoutassistant.composables.workoutPermissionMessage
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.tooling.preview.Preview
import com.gabstra.myworkoutassistant.preview.WearPreviewDevices
import com.gabstra.myworkoutassistant.services.FreeformStopwatch
import androidx.compose.foundation.layout.offset
import com.gabstra.myworkoutassistant.data.AppViewModel
import com.gabstra.myworkoutassistant.data.FreeformHeartRateSource
import com.gabstra.myworkoutassistant.data.HapticsHelper
import com.gabstra.myworkoutassistant.data.HapticsViewModel
import com.gabstra.myworkoutassistant.presentation.theme.MyWorkoutAssistantTheme
import com.gabstra.myworkoutassistant.preview.Watch4Previews
import com.gabstra.myworkoutassistant.services.FreeformHeartRateSourceState
import com.gabstra.myworkoutassistant.services.FreeformHeartRateStatus
import com.gabstra.myworkoutassistant.services.FreeformRecordingFailure
import com.gabstra.myworkoutassistant.services.FreeformRecordingState
import com.gabstra.myworkoutassistant.services.FreeformRecordingStatus
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureJson
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureRunSummary
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureSensorConfig
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureSessionEntity
import com.gabstra.myworkoutassistant.shared.running.DistanceUnit
import java.util.UUID

/**
 * Deterministic previews for the freeform recording pages.
 *
 * Both pages are invoked exactly as production composes them: [FreeformRecordingStatusPage]
 * receives a fixed service state snapshot and, while recording, the real
 * [FreeformHeartRateIndicator] in its overlay slot; [FreeformRecordingControlsPage] receives the
 * same parameters production derives from the session state. No page layout is redrawn here.
 *
 * Fixtures use fixed timestamps, identifiers and synthetic values copied from the durable E2E
 * scenario in `WearRecordingRecapLayoutE2ETest` (same distance, moving duration, calories and HR
 * source snapshot), so captures are reproducible. Every preview is declared for both Watch4 sizes
 * and both font scales through [Watch4Previews].
 */

private const val PREVIEW_START_EPOCH_MS = 100_000L
private const val PREVIEW_NOW_EPOCH_MS = 700_000L
private const val PREVIEW_DISTANCE_METERS = 1_234.0
private const val PREVIEW_MOVING_DURATION_MS = 600_000L
private const val PREVIEW_CALORIES_KCAL = 85
private const val PREVIEW_CALORIES_PER_MINUTE = 8
private const val PREVIEW_HEART_RATE_BPM = 132
private const val PREVIEW_USER_AGE = 30
private const val PREVIEW_MEASURED_MAX_HEART_RATE = 200
private const val PREVIEW_RESTING_HEART_RATE = 60

private val PREVIEW_SESSION_ID = UUID.fromString("40000000-0000-0000-0000-000000000001")
private val PREVIEW_WORKOUT_ID = UUID.fromString("40000000-0000-0000-0000-000000000002")

private fun createPreviewHapticsViewModel(context: Context): HapticsViewModel =
    HapticsViewModel(context, HapticsHelper(context))

private const val LONG_HR_STATUS =
    "Polar H10 A1B2C3D4 (chest strap)\nConnected. Waiting for heart rate data…"

@Watch4Previews
@Composable
private fun FreeformIdlePreview() =
    FreeformRecordingStatusPreview(FreeformRecordingState(status = FreeformRecordingStatus.IDLE))

@Watch4Previews
@Composable
private fun FreeformPreparingPreview() {
    MyWorkoutAssistantTheme { FreeformRecordingPreparation(heartRateStatusText = LONG_HR_STATUS) }
}

/** Timer page with live calories and the real heart-rate ring. */
@Watch4Previews
@Composable
private fun FreeformTimerPreview() = FreeformRecordingStatusPreview(previewRecordingState(), ring = true)

/** Ten-hour session with four-digit calories, without heart rate. */
@Watch4Previews
@Composable
private fun FreeformTimerLargePreview() = FreeformRecordingStatusPreview(
    previewRecordingState().copy(heartRateSelected = false, caloriesKcal = 9_999),
    nowEpochMs = PREVIEW_START_EPOCH_MS + 45_296_000L,
)

@Preview(name = "Watch7 44mm", device = WearPreviewDevices.GALAXY_WATCH7_44MM, showBackground = true)
@Watch4Previews
@Composable
private fun FreeformRunningPreview() =
    FreeformRecordingStatusPreview(previewRecordingState(), ring = true, metricPage = 1)

@Preview(name = "Watch7 44mm", device = WearPreviewDevices.GALAXY_WATCH7_44MM, showBackground = true)
@Watch4Previews
@Composable
private fun FreeformRunningLargePreview() = FreeformRecordingStatusPreview(
    previewRecordingState().copy(
        runDistanceMeters = 123_456.0,
        runMovingDurationMillis = 45_296_000L,
        runMovingDistanceMeters = 7_600.0,
    ),
    nowEpochMs = PREVIEW_START_EPOCH_MS + 45_296_000L,
    ring = true,
    metricPage = 1,
)

@Preview(name = "a396", device = WearPreviewDevices.GALAXY_WATCH4_40MM)
@Preview(name = "b450", device = WearPreviewDevices.GALAXY_WATCH4_44MM)
@Preview(name = "c480", device = WearPreviewDevices.GALAXY_WATCH7_44MM)
@Composable
private fun FreeformStopwatchRunningPreview() = StopwatchPreview(
    FreeformStopwatch(startedAtElapsedMs = 0L, recordsMillis = listOf(83_400L, 71_900L, 65_200L)),
)

@Preview(name = "a396", device = WearPreviewDevices.GALAXY_WATCH4_40MM)
@Preview(name = "b450", device = WearPreviewDevices.GALAXY_WATCH4_44MM)
@Preview(name = "c480", device = WearPreviewDevices.GALAXY_WATCH7_44MM)
@Composable
private fun FreeformStopwatchIdlePreview() = StopwatchPreview(FreeformStopwatch())

@Composable
private fun StopwatchPreview(stopwatch: FreeformStopwatch) {
    PagerChrome(
        page = FreeformHorizontalPage.STOPWATCH,
        extraHeaderSpace = 0.dp,
        extraHeaderTopPadding = 0.dp,
    ) {
        FreeformStopwatchPage(
            extraHeaderSpace = 0.dp,
            stopwatch = stopwatch,
            onStartClick = {},
            onStopClick = {},
            elapsedRealtime = { 83_000L },
        )
    }
}

@Watch4Previews
@Composable
private fun FreeformHeartRateStatusPreview() = FreeformRecordingStatusPreview(
    previewRecordingState().copy(heartRateStatus = FreeformHeartRateStatus.DISCONNECTED),
    heartRateStatusText = LONG_HR_STATUS,
    ring = true,
    metricPage = 2,
)

@Watch4Previews
@Composable
private fun FreeformStoppingPreview() =
    FreeformRecordingStatusPreview(FreeformRecordingState(status = FreeformRecordingStatus.STOPPING))

@Watch4Previews
@Composable
private fun FreeformSavedPreview() = SavedPreview(failure = null)

@Watch4Previews
@Composable
private fun FreeformSavedInterruptedPreview() = SavedPreview(FreeformRecordingFailure.INTERRUPTED)

@Watch4Previews
@Composable
private fun FreeformFailedPermissionPreview() =
    FailedPreview(FreeformRecordingFailure.PERMISSION_REQUIRED)

@Watch4Previews
@Composable
private fun FreeformFailedSensorsPreview() =
    FailedPreview(FreeformRecordingFailure.SENSORS_UNAVAILABLE)

@Watch4Previews
@Composable
private fun FreeformFailedNoSamplesPreview() = FailedPreview(FreeformRecordingFailure.NO_SAMPLES)

@Watch4Previews
@Composable
private fun FreeformFailedStopPreview() = FailedPreview(FreeformRecordingFailure.STOP_FAILED)

@Watch4Previews
@Composable
private fun FreeformControlsActivePreview() =
    FreeformRecordingControlsPreview(keepScreenOn = true, canDiscardRecording = true)

@Watch4Previews
@Composable
private fun FreeformControlsIdlePreview() =
    FreeformRecordingControlsPreview(keepScreenOn = false, canDiscardRecording = false)

@Watch4Previews
@Composable
private fun FreeformStartDialogPreview() =
    ConfirmationPreview(R.string.freeform_recording_start, R.string.freeform_capture_record)

@Watch4Previews
@Composable
private fun FreeformExitActiveDialogPreview() = ConfirmationPreview(
    R.string.freeform_recording_exit_title,
    R.string.freeform_recording_exit_active_stop_message,
)

@Watch4Previews
@Composable
private fun FreeformExitDialogPreview() = ConfirmationPreview(
    R.string.freeform_recording_exit_title,
    R.string.freeform_recording_exit_message,
)

@Watch4Previews
@Composable
private fun FreeformDiscardDialogPreview() = ConfirmationPreview(
    R.string.wear_discard_recording,
    R.string.freeform_recording_discard_confirmation,
)

/** Longest permission rationale a freeform start can show. */
@Watch4Previews
@Composable
private fun FreeformPermissionDialogPreview() {
    MyWorkoutAssistantTheme {
        PermissionRequestDialog(
            title = stringResource(R.string.wear_workout_permissions),
            message = workoutPermissionMessage(
                listOf(
                    Manifest.permission.BODY_SENSORS,
                    Manifest.permission.BLUETOOTH_CONNECT,
                    Manifest.permission.ACCESS_FINE_LOCATION,
                    Manifest.permission.POST_NOTIFICATIONS,
                    Manifest.permission.ACTIVITY_RECOGNITION,
                ),
            ),
            onContinue = {},
            onDismiss = {},
        )
    }
}

/** Freeform sensor section of the home settings dialog. */
@Watch4Previews
@Composable
private fun FreeformSettingsSensorsPreview() = SettingsPreview(initialItemIndex = 3)

@Watch4Previews
@Composable
private fun FreeformSettingsGpsPreview() = SettingsPreview(initialItemIndex = 13)

@Watch4Previews
@Composable
private fun FreeformSettingsSourcesPreview() = SettingsPreview(initialItemIndex = 16)

/** Home entry into freeform; with no workouts it sits on the first screen. */
@Watch4Previews
@Composable
private fun FreeformHomeEntryPreview() {
    MyWorkoutAssistantTheme {
        WorkoutSelectionContent(
            workoutSections = emptyList(),
            completedWorkoutHistories = emptyList(),
            userAge = PREVIEW_USER_AGE,
            currentYear = 2026,
            canScheduleExactAlarms = true,
            canUseFullScreenIntent = true,
            isPhoneConnectedAndHasApp = false,
            showFreeformEntry = true,
            onVersionLongClick = {},
            onOpenReminderSettings = {},
            onOpenFullScreenSettings = {},
            onOpenPhoneApp = {},
            onWorkoutClick = {},
            onFreeformClick = {},
            onSettingsClick = {},
        )
    }
}

/** The heart-rate readout after tapping (percentage, source) and long-pressing (source). */
@Watch4Previews
@Composable
private fun FreeformHrPercentPreview() = HrReadoutPreview(FreeformHeartRateSource.WATCH_SENSOR, 1)

@Watch4Previews
@Composable
private fun FreeformHrSensorSourcePreview() = HrReadoutPreview(FreeformHeartRateSource.WATCH_SENSOR, 2)

@Watch4Previews
@Composable
private fun FreeformHrWhoopSourceRunningPreview() =
    HrReadoutPreview(FreeformHeartRateSource.WHOOP_BLE, 2, metricPage = 1)

@Watch4Previews
@Composable
private fun FreeformHrNoSignalPreview() =
    HrReadoutPreview(FreeformHeartRateSource.WATCH_SENSOR, 0, bpm = null)

@Composable
private fun HrReadoutPreview(
    source: FreeformHeartRateSource,
    hrDisplayMode: Int,
    metricPage: Int = 0,
    bpm: Int? = PREVIEW_HEART_RATE_BPM,
) = FreeformRecordingStatusPreview(
    previewRecordingState(source, bpm),
    ring = true,
    metricPage = metricPage,
    hrDisplayMode = hrDisplayMode,
)

@Composable
private fun SettingsPreview(initialItemIndex: Int) {
    MyWorkoutAssistantTheme {
        WearSettingsDialog(
            onProfileSelectorClick = {},
            onClearLocalData = {},
            onDismiss = {},
            initialItemIndex = initialItemIndex,
        )
    }
}

@Composable
private fun ConfirmationPreview(title: Int, message: Int) {
    MyWorkoutAssistantTheme {
        CustomDialogYesOnLongPress(
            show = true,
            title = stringResource(title),
            message = stringResource(message),
            handleYesClick = {},
            handleNoClick = {},
        )
    }
}

@Composable
private fun SavedPreview(failure: FreeformRecordingFailure?) {
    val session = previewSavedSession()
    FreeformRecordingStatusPreview(
        FreeformRecordingState(
            status = FreeformRecordingStatus.SAVED,
            failure = failure,
            lastSavedSessionId = session.id,
            lastSavedStartedAtEpochMs = session.startedAtEpochMs,
        ),
        savedSession = session,
    )
}

@Composable
private fun FailedPreview(failure: FreeformRecordingFailure) =
    FreeformRecordingStatusPreview(
        FreeformRecordingState(
            status = FreeformRecordingStatus.FAILED,
            startedAtEpochMs = PREVIEW_START_EPOCH_MS,
            failure = failure,
        ),
    )

/** The recording page with the same top bar and pager chrome production composes around it. */
@Composable
private fun FreeformRecordingStatusPreview(
    state: FreeformRecordingState,
    savedSession: MotionCaptureSessionEntity? = null,
    heartRateStatusText: String? = null,
    nowEpochMs: Long = PREVIEW_NOW_EPOCH_MS,
    ring: Boolean = false,
    metricPage: Int = 0,
    hrDisplayMode: Int = 0,
) {
    val indicatorViewModel = remember(hrDisplayMode) {
        AppViewModel().apply { repeat(hrDisplayMode) { switchHrDisplayMode() } }
    }
    val context = LocalContext.current
    val hapticsViewModel = remember(context) { createPreviewHapticsViewModel(context) }
    val fontScaleIncrease = (LocalDensity.current.fontScale - 1f).coerceAtLeast(0f)
    PagerChrome(
        page = FreeformHorizontalPage.RECORDING,
        extraHeaderSpace = 50.dp * fontScaleIncrease,
        extraHeaderTopPadding = 30.dp * fontScaleIncrease,
        offsetIndicator = ring,
    ) {
        FreeformRecordingStatusPage(
            extraHeaderSpace = 50.dp * fontScaleIncrease,
            state = state,
            savedSession = savedSession,
            savedSessionResolved = true,
            nowEpochMs = nowEpochMs,
            distanceUnit = DistanceUnit.KILOMETERS,
            showCalories = true,
            heartRateStatusText = heartRateStatusText,
            showHeartRateOverlay = ring,
            heartRateOverlay = if (ring) {
                {
                    FreeformHeartRateIndicator(
                        state = state,
                        appViewModel = indicatorViewModel,
                        hapticsViewModel = hapticsViewModel,
                        age = PREVIEW_USER_AGE,
                        measuredMaxHeartRate = PREVIEW_MEASURED_MAX_HEART_RATE,
                        restingHeartRate = PREVIEW_RESTING_HEART_RATE,
                        onCycleSource = {},
                    )
                }
            } else null,
            onStartClick = {},
            onStopClick = {},
            onCloseClick = {},
            initialMetricPage = metricPage,
        )
    }
}

@Composable
private fun FreeformRecordingControlsPreview(
    keepScreenOn: Boolean,
    canDiscardRecording: Boolean,
) {
    val fontScaleIncrease = (LocalDensity.current.fontScale - 1f).coerceAtLeast(0f)
    PagerChrome(
        page = FreeformHorizontalPage.CONTROLS,
        extraHeaderSpace = 50.dp * fontScaleIncrease,
        extraHeaderTopPadding = 30.dp * fontScaleIncrease,
    ) {
        Box(modifier = Modifier.fillMaxSize().clipToBounds()) {
            FreeformRecordingControlsPage(
                extraHeaderSpace = 50.dp * fontScaleIncrease,
                keepScreenOn = keepScreenOn,
                canDiscardRecording = canDiscardRecording,
                onToggleKeepScreenOn = {},
                onDiscardRecordingClick = {},
            )
        }
    }
}

@Composable
private fun PagerChrome(
    page: FreeformHorizontalPage,
    extraHeaderSpace: Dp,
    extraHeaderTopPadding: Dp,
    offsetIndicator: Boolean = false,
    content: @Composable () -> Unit,
) {
    MyWorkoutAssistantTheme {
        val pagerState = rememberPagerState(
            initialPage = page.ordinal,
            pageCount = {
                if (page == FreeformHorizontalPage.STOPWATCH) FreeformHorizontalPage.entries.size
                else FreeformHorizontalPage.STOPWATCH.ordinal
            },
        )
        Box(modifier = Modifier.fillMaxSize()) {
            CustomHorizontalPager(
                modifier = Modifier.fillMaxSize(),
                pagerState = pagerState,
                animatePages = false,
                movingPlaceholder = null,
                indicatorModifier = if (offsetIndicator) Modifier.offset(y = 4.dp) else Modifier,
            ) { index -> if (index == page.ordinal) content() }
            FreeformRecordingTopBar(
                extraHeaderSpace,
                extraHeaderTopPadding,
                modifier = Modifier.align(Alignment.TopCenter),
            )
        }
    }
}

/** The exact recording snapshot shape used by the E2E scenario, with fixed values. */
private fun previewRecordingState(
    source: FreeformHeartRateSource = FreeformHeartRateSource.WATCH_SENSOR,
    bpm: Int? = PREVIEW_HEART_RATE_BPM,
): FreeformRecordingState {
    val sourceState = FreeformHeartRateSourceState(
        source = source,
        available = true,
        collecting = true,
        status = FreeformHeartRateStatus.STREAMING,
        bpm = bpm,
        hasProducedSample = bpm != null,
    )
    return FreeformRecordingState(
        status = FreeformRecordingStatus.RECORDING,
        startedAtEpochMs = PREVIEW_START_EPOCH_MS,
        heartRateSelected = true,
        heartRateSource = source,
        heartRateCollecting = true,
        heartRateStatus = FreeformHeartRateStatus.STREAMING,
        heartRateSources = setOf(source),
        heartRateSourceStates = mapOf(source to sourceState),
        heartRateBpmBySource = bpm?.let { mapOf(source to it) }.orEmpty(),
        caloriesKcal = PREVIEW_CALORIES_KCAL,
        caloriesPerMinute = PREVIEW_CALORIES_PER_MINUTE,
        calorieEstimateAvailable = true,
        runDistanceMeters = PREVIEW_DISTANCE_METERS,
        runMovingDurationMillis = PREVIEW_MOVING_DURATION_MS,
        runMovingDistanceMeters = PREVIEW_DISTANCE_METERS,
        runningGpsEnabled = true,
    )
}

/**
 * Completed session whose stored sensor config carries the same freeform run summary and calorie
 * estimate the status page reads from the database in production.
 */
private fun previewSavedSession(): MotionCaptureSessionEntity =
    MotionCaptureSessionEntity(
        id = PREVIEW_SESSION_ID,
        workoutId = PREVIEW_WORKOUT_ID,
        workoutHistoryId = null,
        status = "COMPLETED",
        startedAtEpochMs = PREVIEW_START_EPOCH_MS,
        endedAtEpochMs = PREVIEW_NOW_EPOCH_MS,
        deviceManufacturer = "Samsung",
        deviceModel = "Galaxy Watch",
        deviceName = "Watch",
        appVersion = "preview",
        sessionDirectoryName = "preview-freeform-session",
        exerciseCandidatesJson = "[]",
        sensorConfigJson = MotionCaptureJson.sensorConfigToJson(
            MotionCaptureSensorConfig(
                freeform = true,
                runSummary = MotionCaptureRunSummary(
                    totalDistanceMeters = PREVIEW_DISTANCE_METERS,
                    durationMillis = PREVIEW_MOVING_DURATION_MS,
                    movingDurationMillis = PREVIEW_MOVING_DURATION_MS,
                    movingDistanceMeters = PREVIEW_DISTANCE_METERS,
                ),
                freeformCaloriesKcal = PREVIEW_CALORIES_KCAL,
            )
        ),
    )
