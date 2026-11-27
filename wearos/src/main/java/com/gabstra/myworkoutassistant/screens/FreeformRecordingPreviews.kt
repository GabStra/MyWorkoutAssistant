package com.gabstra.myworkoutassistant.screens

import android.content.Context
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import com.gabstra.myworkoutassistant.data.AppViewModel
import com.gabstra.myworkoutassistant.data.FreeformHeartRateSource
import com.gabstra.myworkoutassistant.data.HapticsHelper
import com.gabstra.myworkoutassistant.data.HapticsViewModel
import com.gabstra.myworkoutassistant.presentation.theme.MyWorkoutAssistantTheme
import com.gabstra.myworkoutassistant.preview.WearDevicePreviews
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
import com.gabstra.myworkoutassistant.shared.viewmodels.HeartRateChangeViewModel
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
 * source snapshot), so captures are reproducible. Every preview is declared for both viewports
 * through [WearDevicePreviews].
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

// Constructed outside composition, matching HeartRateCircularChart's preview fixtures.
private val previewAppViewModel = AppViewModel()
private val previewHeartRateChangeViewModel = HeartRateChangeViewModel()

private fun createPreviewHapticsViewModel(context: Context): HapticsViewModel =
    HapticsViewModel(context, HapticsHelper(context))

@WearDevicePreviews
@Composable
private fun FreeformRecordingIdlePreview() {
    FreeformRecordingStatusPreview(
        state = FreeformRecordingState(status = FreeformRecordingStatus.IDLE),
        savedSession = null,
    )
}

/**
 * Recording with the production distance/pace block, live calories and the real heart-rate ring.
 * A 600 s moving duration over 1.234 km renders the same 08:06 moving pace asserted by the E2E
 * scenario, while the elapsed timer reads 10:00.
 */
@WearDevicePreviews
@Composable
private fun FreeformRecordingActivePreview() {
    val state = previewRecordingState()
    val context = LocalContext.current
    val hapticsViewModel = remember(context) { createPreviewHapticsViewModel(context) }

    FreeformRecordingStatusPreview(state = state, savedSession = null) {
        FreeformHeartRateIndicator(
            state = state,
            appViewModel = previewAppViewModel,
            hapticsViewModel = hapticsViewModel,
            heartRateChangeViewModel = previewHeartRateChangeViewModel,
            age = PREVIEW_USER_AGE,
            measuredMaxHeartRate = PREVIEW_MEASURED_MAX_HEART_RATE,
            restingHeartRate = PREVIEW_RESTING_HEART_RATE,
            onCycleSource = {},
        )
    }
}

/** Saved session recap: duration, full distance, moving pace and the stored calorie estimate. */
@WearDevicePreviews
@Composable
private fun FreeformRecordingSavedPreview() {
    val session = previewSavedSession()
    FreeformRecordingStatusPreview(
        state = FreeformRecordingState(
            status = FreeformRecordingStatus.SAVED,
            lastSavedSessionId = session.id,
            lastSavedStartedAtEpochMs = session.startedAtEpochMs,
        ),
        savedSession = session,
    )
}

/** Failed stop keeps the production retry-stop action on the status page. */
@WearDevicePreviews
@Composable
private fun FreeformRecordingStopFailedPreview() {
    FreeformRecordingStatusPreview(
        state = FreeformRecordingState(
            status = FreeformRecordingStatus.FAILED,
            startedAtEpochMs = PREVIEW_START_EPOCH_MS,
            failure = FreeformRecordingFailure.STOP_FAILED,
        ),
        savedSession = null,
    )
}

/** Active-session controls: screen kept awake and the discard action available. */
@WearDevicePreviews
@Composable
private fun FreeformRecordingControlsActivePreview() {
    FreeformRecordingControlsPreview(
        keepScreenOn = true,
        canDiscardRecording = true,
    )
}

/** Idle-session controls: screen may dim and no session exists to discard. */
@WearDevicePreviews
@Composable
private fun FreeformRecordingControlsIdlePreview() {
    FreeformRecordingControlsPreview(
        keepScreenOn = false,
        canDiscardRecording = false,
    )
}

@Composable
private fun FreeformRecordingStatusPreview(
    state: FreeformRecordingState,
    savedSession: MotionCaptureSessionEntity?,
    heartRateOverlay: (@Composable () -> Unit)? = null,
) {
    MyWorkoutAssistantTheme {
        FreeformRecordingStatusPage(
            extraHeaderSpace = 0.dp,
            state = state,
            savedSession = savedSession,
            savedSessionResolved = true,
            nowEpochMs = PREVIEW_NOW_EPOCH_MS,
            distanceUnit = DistanceUnit.KILOMETERS,
            showCalories = true,
            heartRateStatusText = null,
            showHeartRateOverlay = heartRateOverlay != null,
            heartRateOverlay = heartRateOverlay,
            onStartClick = {},
            onStopClick = {},
            onCloseClick = {},
        )
    }
}

@Composable
private fun FreeformRecordingControlsPreview(
    keepScreenOn: Boolean,
    canDiscardRecording: Boolean,
) {
    MyWorkoutAssistantTheme {
        Box(modifier = Modifier.fillMaxSize().clipToBounds()) {
            FreeformRecordingControlsPage(
                extraHeaderSpace = 0.dp,
                keepScreenOn = keepScreenOn,
                canDiscardRecording = canDiscardRecording,
                onToggleKeepScreenOn = {},
                onDiscardRecordingClick = {},
            )
        }
    }
}

/** The exact recording snapshot shape used by the E2E scenario, with fixed values. */
private fun previewRecordingState(): FreeformRecordingState {
    val source = FreeformHeartRateSource.WATCH_SENSOR
    val sourceState = FreeformHeartRateSourceState(
        source = source,
        available = true,
        collecting = true,
        status = FreeformHeartRateStatus.STREAMING,
        bpm = PREVIEW_HEART_RATE_BPM,
        hasProducedSample = true,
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
        heartRateBpmBySource = mapOf(source to PREVIEW_HEART_RATE_BPM),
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