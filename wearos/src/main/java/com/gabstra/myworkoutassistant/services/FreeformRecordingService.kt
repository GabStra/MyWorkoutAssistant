package com.gabstra.myworkoutassistant.services

import android.Manifest
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener
import android.hardware.SensorManager
import android.location.LocationListener
import android.location.LocationManager
import android.os.Build
import android.os.IBinder
import android.os.Looper
import android.os.PowerManager
import android.os.SystemClock
import android.util.Log
import androidx.core.content.ContextCompat
import androidx.core.content.getSystemService
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.data.ExternalHeartRateConnectionState
import com.gabstra.myworkoutassistant.data.ExternalHeartRateDeviceController
import com.gabstra.myworkoutassistant.data.ExternalHrSample
import com.gabstra.myworkoutassistant.data.FreeformCaptureFailure
import com.gabstra.myworkoutassistant.data.FreeformExternalHeartRateSources
import com.gabstra.myworkoutassistant.data.FreeformHeartRateSource
import com.gabstra.myworkoutassistant.data.FreeformHeartRateSourceCatalog
import com.gabstra.myworkoutassistant.data.FreeformHeartRatePermissions
import com.gabstra.myworkoutassistant.samsung.probeSamsungHeartRate
import com.gabstra.myworkoutassistant.data.FreeformSensorPreferences
import com.gabstra.myworkoutassistant.data.CyclingPowerPreferences
import com.gabstra.myworkoutassistant.shared.cycling.BleCyclingPowerSource
import com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerDevice
import com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerReading
import com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerStatus
import com.gabstra.myworkoutassistant.data.MotionCaptureCoordinator
import com.gabstra.myworkoutassistant.data.PolarViewModel
import com.gabstra.myworkoutassistant.data.WhoopHeartRateViewModel
import com.gabstra.myworkoutassistant.composables.missingWorkoutPermissions
import com.gabstra.myworkoutassistant.notifications.FreeformRecordingNotifications
import com.gabstra.myworkoutassistant.notifications.OPEN_FREEFORM_RECORDING_ACTION
import com.gabstra.myworkoutassistant.repository.MeasureMessageSensor
import com.gabstra.myworkoutassistant.repository.MotionSensorRepository
import com.gabstra.myworkoutassistant.repository.SamsungSensorDataRepository
import com.gabstra.myworkoutassistant.repository.SensorDataRepository
import com.gabstra.myworkoutassistant.shared.AppDatabase
import com.gabstra.myworkoutassistant.shared.ExternalHeartRateConfig
import com.gabstra.myworkoutassistant.shared.HeartRateSource
import com.gabstra.myworkoutassistant.shared.WorkoutStoreRepository
import com.gabstra.myworkoutassistant.shared.getEffectiveMaxHeartRate
import com.gabstra.myworkoutassistant.shared.motion.MotionSampleSource
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureRunSummary
import com.gabstra.myworkoutassistant.shared.motion.MotionSensorSample
import com.gabstra.myworkoutassistant.shared.motion.MotionSensorType
import com.gabstra.myworkoutassistant.shared.utils.LiveCalorieAccumulator
import com.gabstra.myworkoutassistant.shared.utils.estimateKcalPerMinute
import com.gabstra.myworkoutassistant.shared.utils.HeartRateQuality
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.Job
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.cancelAndJoin
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import java.util.Calendar
import java.util.UUID
import kotlin.coroutines.coroutineContext
import kotlin.math.roundToInt

/** Waits only on readings accepted by the collector's existing BPM/quality validation. */
internal suspend fun awaitFreeformHeartRateReadiness(
    bpmBySource: StateFlow<Map<FreeformHeartRateSource, Int>>,
    permittedSources: Set<FreeformHeartRateSource>,
    heartRateOnly: Boolean,
): Boolean {
    // Cold optical sensors can need over 30s to acquire valid BPM. HR-only sessions have no
    // motion fallback, so allow a bounded warmup without accepting zero/low-quality readings.
    val timeoutMs = if (heartRateOnly) 60_000L else 5_000L
    return withTimeoutOrNull(timeoutMs) {
        bpmBySource.first { readings -> permittedSources.any { it in readings } }
        true
    } == true
}

enum class FreeformRecordingStatus {
    IDLE,
    STARTING,
    RECORDING,
    STOPPING,
    SAVED,
    FAILED,
}

enum class FreeformRecordingFailure {
    NO_SENSORS_SELECTED,
    SENSORS_UNAVAILABLE,
    PERMISSION_REQUIRED,
    NO_SAMPLES,
    LOW_STORAGE,
    START_FAILED,
    STOP_FAILED,
    INTERRUPTED,
}

/** Truthful state of the heart-rate link for the current freeform session. */
enum class FreeformHeartRateStatus {
    INACTIVE,
    PREPARING,
    CONNECTING,
    STREAMING,
    DISCONNECTED,
    UNAVAILABLE,
}

/** Outcome of preparing the selected heart-rate source before any session is created. */
internal enum class FreeformHeartRatePreparationResult {
    READY,
    TIMED_OUT,
    PERMISSION_REQUIRED,
    UNAVAILABLE,
    NO_SAMPLES,
}

data class FreeformRecordingState(
    val cyclingPowerSelected: Boolean = false,
    val cyclingPowerStatus: CyclingPowerStatus = CyclingPowerStatus.IDLE,
    val cyclingPowerReading: CyclingPowerReading? = null,
    val status: FreeformRecordingStatus = FreeformRecordingStatus.IDLE,
    /** Start of the live session; null once the session has been saved. */
    val startedAtEpochMs: Long? = null,
    /** Start of the most recently saved session, kept for the confirmation screen. */
    val lastSavedStartedAtEpochMs: Long? = null,
    val failure: FreeformRecordingFailure? = null,
    /** Heart rate was part of the selection snapshotted when this recording started. */
    val heartRateSelected: Boolean = false,
    /** Effective heart-rate source for this recording; fixed until it ends. */
    val heartRateSource: FreeformHeartRateSource? = null,
    /** The service currently owns a heart-rate collector for this recording. */
    val heartRateCollecting: Boolean = false,
    /** Link state of the selected heart-rate source; never implies data before [STREAMING]. */
    val heartRateStatus: FreeformHeartRateStatus = FreeformHeartRateStatus.INACTIVE,
    /** Localized explanation for [heartRateStatus], e.g. an unavailable config or disconnect. */
    val heartRateStatusMessage: String? = null,
    /** Every heart-rate source snapshotted for this session (enabled, including unavailable). */
    val heartRateSources: Set<FreeformHeartRateSource> = emptySet(),
    /** Per-source link state; never folded into another source's identity. */
    val heartRateSourceStates: Map<FreeformHeartRateSource, FreeformHeartRateSourceState> =
        emptyMap(),
    /** Latest BPM per source, used to render the live indicator without averaging. */
    val heartRateBpmBySource: Map<FreeformHeartRateSource, Int> = emptyMap(),
    /** Gross heart-rate calories accumulated for this recording, matching timed sets. */
    val caloriesKcal: Int = 0,
    /** Current selected-source burn rate; zero while that source is not streaming. */
    val caloriesPerMinute: Int = 0,
    /** The session profile snapshot passed validation, so an estimate can be displayed. */
    val calorieEstimateAvailable: Boolean = false,
    /** True while an explicit discard is deleting the current session. */
    val discardInProgress: Boolean = false,
    /** Terminal marker: the current recording was discarded and must not be shown as saved. */
    val discarded: Boolean = false,
    /** Distance from accepted GPS fixes, or null until a fix has been received. */
    val runDistanceMeters: Double? = null,
    /**
     * Confirmed movement time for moving pace, or null until it is measured. Null is also used
     * when no step signal is available: the UI must show an unavailable pace, never fall back to
     * total session time and call it movement.
     */
    val runMovingDurationMillis: Long? = null,
    /**
     * GPS distance covered inside the same confirmed movement intervals as
     * [runMovingDurationMillis], or null when movement is not measured. This is the moving-pace
     * numerator; [runDistanceMeters] stays the full accepted GPS distance for display.
     */
    val runMovingDistanceMeters: Double? = null,
    val runningGpsEnabled: Boolean = false,
    val lastSavedSessionId: UUID? = null,
) {
    val isActive: Boolean
        get() = status == FreeformRecordingStatus.STARTING ||
            status == FreeformRecordingStatus.RECORDING ||
            status == FreeformRecordingStatus.STOPPING ||
            (status == FreeformRecordingStatus.FAILED &&
                failure == FreeformRecordingFailure.STOP_FAILED)

    /**
     * External stop requests are only honored once capture is established. Preparation must finish
     * (or fail) before a session exists, so a notification action or service intent cannot cancel a
     * start attempt midway. A failed save remains stoppable so its retry action keeps working.
     */
    val canStopRecording: Boolean
        get() = status == FreeformRecordingStatus.RECORDING ||
            (status == FreeformRecordingStatus.FAILED &&
                failure == FreeformRecordingFailure.STOP_FAILED)
}

/** Truthful per-source state for one enabled freeform heart-rate collector. */
data class FreeformHeartRateSourceState(
    val source: FreeformHeartRateSource,
    val available: Boolean = false,
    val collecting: Boolean = false,
    val status: FreeformHeartRateStatus = FreeformHeartRateStatus.INACTIVE,
    val message: String? = null,
    val bpm: Int? = null,
    val hasProducedSample: Boolean = false,
)

/** Immutable profile snapshot used for one freeform session's calorie estimate. */
internal data class FreeformCalorieProfile(
    val weightKg: Double,
    val ageYears: Int,
    val female: Boolean?,
    val vo2MaxMlKgMin: Double?,
    val measuredMaxHeartRate: Int?,
    val restingHeartRate: Int?,
)

/** Oldest age treated as a real person; anything above this is unset/corrupt profile data. */
private const val MAX_PLAUSIBLE_AGE_YEARS = 120

/**
 * Validates the profile inputs before they can drive a calorie estimate. An unset birth year is
 * stored as 0 (or a placeholder), which would otherwise look like an age of more than a century and
 * make the Keytel fallback report hundreds of kcal/min. Missing inputs return null so the tracker
 * reports zero instead of inventing an implausible rate.
 */
internal fun buildFreeformCalorieProfile(
    weightKg: Double,
    birthDateYear: Int,
    currentYear: Int,
    female: Boolean?,
    vo2MaxMlKgMin: Double?,
    measuredMaxHeartRate: Int?,
    restingHeartRate: Int?,
): FreeformCalorieProfile? {
    if (!weightKg.isFinite() || weightKg <= 0.0) return null
    if (birthDateYear <= 0 || birthDateYear > currentYear) return null
    val ageYears = currentYear - birthDateYear
    if (ageYears !in 1..MAX_PLAUSIBLE_AGE_YEARS) return null
    return FreeformCalorieProfile(
        weightKg = weightKg,
        ageYears = ageYears,
        female = female,
        vo2MaxMlKgMin = vo2MaxMlKgMin,
        measuredMaxHeartRate = measuredMaxHeartRate,
        restingHeartRate = restingHeartRate,
    )
}

/**
 * Service-owned calorie integral for a freeform session.
 *
 * Only the single selected live heart-rate source feeds it. A source switch or a
 * non-streaming selected source ends the current integration run without
 * clearing the total, so the next sample starts a new baseline and a
 * disconnected gap is never charged. The math deliberately mirrors the timed
 * set feed: gross kcal/min, integrated at the previous sample's rate.
 */
internal class FreeformCalorieTracker {

    private val accumulator = LiveCalorieAccumulator()
    private var profile: FreeformCalorieProfile? = null
    private var activeSource: FreeformHeartRateSource? = null
    private var streaming = false
    private var hasEstimate = false

    var caloriesKcal: Int = 0
        private set
    var caloriesPerMinute: Int = 0
        private set

    /** Starts a fresh recording: clears both the total and the source baseline. */
    @Synchronized
    fun reset(profile: FreeformCalorieProfile?) {
        accumulator.reset()
        this.profile = profile
        activeSource = null
        streaming = false
        hasEstimate = false
        caloriesKcal = 0
        caloriesPerMinute = 0
    }

    /**
     * Installs the profile that was read off the main thread after [reset]. The session total stays
     * untouched, so a slow profile read can never restart an already-running recording.
     */
    @Synchronized
    fun updateProfile(profile: FreeformCalorieProfile?) {
        this.profile = profile
    }

    /**
     * Applies the selected source and whether it is currently delivering usable
     * readings. Both a source change and a stream break preserve the total but
     * drop the interval baseline; the reported rate is zero while not streaming.
     */
    @Synchronized
    fun onSelectionChanged(
        source: FreeformHeartRateSource?,
        isStreaming: Boolean,
    ) {
        if (source != activeSource) {
            accumulator.breakRun()
            activeSource = source
            // The previous source's rate belongs to a stream that is no longer selected. Zero it
            // immediately; the new source's first sample repopulates the displayed rate.
            caloriesPerMinute = 0
        }
        if (!isStreaming) {
            accumulator.breakRun()
            caloriesPerMinute = 0
        }
        streaming = isStreaming
    }

    /**
     * Folds one reading into the total. Samples from any other source and all
     * samples while the selected source is not streaming are ignored, so two
     * concurrent streams can never be charged into the same interval.
     */
    @Synchronized
    fun onSample(
        source: FreeformHeartRateSource,
        heartRateBpm: Int,
        elapsedMillis: Long,
    ) {
        if (!streaming || source != activeSource || heartRateBpm <= 0) return
        val snapshot = profile ?: return
        hasEstimate = true
        val cumulativeKcal = accumulator.onSample(
            heartRateBpm = heartRateBpm,
            elapsedMillis = elapsedMillis,
            maxIntervalMillis = MAX_SAMPLE_INTERVAL_MILLIS,
            rejectGapLongerThanMillis = MAX_SAMPLE_INTERVAL_MILLIS,
        ) { hr -> kcalPerMinute(snapshot, hr) }
        caloriesKcal = cumulativeKcal.roundToInt()
        caloriesPerMinute = kcalPerMinute(snapshot, heartRateBpm)
            .coerceAtLeast(0.0)
            .roundToInt()
    }

    @Synchronized
    fun estimatedCaloriesOrNull(): Int? = caloriesKcal.takeIf { hasEstimate }

    private fun kcalPerMinute(profile: FreeformCalorieProfile, heartRateBpm: Int): Double =
        estimateKcalPerMinute(
            heartRateBpm = heartRateBpm,
            weightKg = profile.weightKg,
            ageYears = profile.ageYears,
            female = profile.female,
            vo2MaxMlKgMin = profile.vo2MaxMlKgMin,
            maxHeartRateBpm = getEffectiveMaxHeartRate(
                profile.ageYears,
                profile.measuredMaxHeartRate,
            ),
            restingHeartRateBpm = profile.restingHeartRate,
        )

    private companion object {
        /**
         * Freeform has no set boundary: a selected source that goes silent without a status change
         * must not be charged at its last rate for up to two minutes. A source-specific interval
         * above this is treated as unknown time and only seeds a new baseline.
         */
        const val MAX_SAMPLE_INTERVAL_MILLIS = 15_000L
    }
}

/**
 * Picks the single source that feeds the live BPM indicator. Recording never depends on this
 * choice: every enabled source keeps its own collector. The explicit live choice wins while it is
 * enabled and available; otherwise the first enabled source that is actually available is used so
 * an unavailable strap cannot leave the indicator permanently blank. Only when no source is
 * available does the first enabled source remain selected so the UI can show its truthful status.
 * The indicator never averages or merges sources.
 */
internal fun chooseActiveHeartRateSource(
    enabled: Set<FreeformHeartRateSource>,
    available: Set<FreeformHeartRateSource>,
    preferred: FreeformHeartRateSource?,
): FreeformHeartRateSource? {
    if (enabled.isEmpty()) return null
    preferred?.takeIf { it in enabled && it in available }?.let { return it }
    return FreeformHeartRateSource.entries.firstOrNull { it in enabled && it in available }
        ?: FreeformHeartRateSource.entries.firstOrNull { it in enabled }
}

/**
 * Publishes an explicit live-indicator choice in the same state snapshot that owns the label,
 * status, message and per-source BPM values. The caller must use this instead of only mutating the
 * live source flow: otherwise the screen keeps labeling the previous stream until that stream's
 * next sample happens to refresh [FreeformRecordingState.heartRateSource].
 */
internal fun FreeformRecordingState.withSelectedLiveHeartRateSource(
    source: FreeformHeartRateSource,
    bpmBySource: Map<FreeformHeartRateSource, Int>,
): FreeformRecordingState? {
    if (source !in heartRateSources) return null
    val sourceState = heartRateSourceStates[source]
    return copy(
        heartRateSource = source,
        heartRateStatus = sourceState?.status ?: heartRateStatus,
        heartRateStatusMessage = sourceState?.message,
        // Every other source keeps its own reading; the selection only changes which one the
        // single live indicator displays.
        heartRateBpmBySource = bpmBySource,
    )
}

/**
 * True only while the selected source is the one actually producing a recording: the session is
 * live, that source is streaming and its collector still owns the link. Calorie integration and
 * the displayed rate are gated on this single predicate.
 */
internal fun FreeformRecordingState.isCalorieSourceStreaming(): Boolean {
    if (status != FreeformRecordingStatus.RECORDING) return false
    val sourceState = heartRateSource?.let { heartRateSourceStates[it] } ?: return false
    return sourceState.status == FreeformHeartRateStatus.STREAMING && sourceState.collecting
}

/**
 * The selected source's live BPM, taken from the same snapshot that names the source and reports
 * its link. A reading retained across a drop is not live, so the indicator falls back to its
 * disconnected state instead of showing a stale number.
 */
internal fun FreeformRecordingState.selectedFreeformHeartRateBpm(): Int? {
    val source = heartRateSource ?: return null
    val sourceState = heartRateSourceStates[source] ?: return null
    if (sourceState.status != FreeformHeartRateStatus.STREAMING || !sourceState.collecting) {
        return null
    }
    return heartRateBpmBySource[source]
}

/**
 * Value handed to the heart-rate ring. The chart renders its SensorsOff state at 0, so an
 * unavailable link must never forward a retained BPM.
 */
internal fun FreeformRecordingState.freeformIndicatorBpm(): Int =
    selectedFreeformHeartRateBpm() ?: 0

/**
 * Pure form of the service's per-source snapshot update. It owns the selected-source fallback,
 * aggregate collecting flag and link status so the service and deterministic tests reduce state
 * through the same code. Returns null once the session no longer accepts collector updates.
 */
internal fun FreeformRecordingState.withHeartRateSourceStateUpdate(
    source: FreeformHeartRateSource,
    bpmBySource: Map<FreeformHeartRateSource, Int>,
    preferredSource: FreeformHeartRateSource?,
    transform: (FreeformHeartRateSourceState) -> FreeformHeartRateSourceState,
): FreeformRecordingState? {
    if (status != FreeformRecordingStatus.STARTING &&
        status != FreeformRecordingStatus.RECORDING
    ) {
        return null
    }
    val states = heartRateSourceStates.toMutableMap()
    states[source] = transform(states[source] ?: FreeformHeartRateSourceState(source = source))
    val active = chooseActiveHeartRateSource(
        enabled = heartRateSources,
        available = states.filterValues { it.available }.keys,
        preferred = preferredSource,
    )
    val activeState = active?.let { states[it] }
        ?: states[source]?.takeIf { heartRateSources.isNotEmpty() }
    return copy(
        heartRateSource = active,
        heartRateSourceStates = states,
        heartRateCollecting = states.values.any { it.collecting },
        heartRateStatus = activeState?.status ?: FreeformHeartRateStatus.INACTIVE,
        heartRateStatusMessage = activeState?.message,
        heartRateBpmBySource = bpmBySource,
    )
}

/**
 * A terminal outcome may only replace a live session that no discard already owns. Guards against
 * a stop coroutine publishing SAVED/NO_SAMPLES after an explicit discard moved the state to IDLE.
 */
internal fun FreeformRecordingState.canPublishTerminalOutcome(
    discardRequested: Boolean,
): Boolean = !discardRequested && !discardInProgress && isActive

/**
 * Keeps a freeform sensor session alive independently of the activity and owns its ongoing
 * notification. The capture coroutine must not live in a ViewModel scope: leaving the recording
 * page (or recreating the activity) must not stop the recording.
 */
class FreeformRecordingService : Service() {

    private val serviceScope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
    private var coordinator: MotionCaptureCoordinator? = null
    private var cyclingPowerSource: BleCyclingPowerSource? = null
    private var cyclingPowerStatusJob: Job? = null
    private var cyclingPowerDeviceForSession: CyclingPowerDevice? = null
    private var observingCoordinator = false
    private var startJob: Job? = null
    /** Coordinator-side start attempt; cancelled when a stop must not leave an orphan session. */
    private var coordinatorStartJob: Job? = null
    private var stopJob: Job? = null
    private var discardJob: Job? = null
    /** One concurrent collector per enabled source. */
    private val heartRateJobs = mutableMapOf<FreeformHeartRateSource, Job>()
    /** Per-source generation so an old collector cannot clear a newer collector's state. */
    private val heartRateCollectorGenerations =
        mutableMapOf<FreeformHeartRateSource, Long>()
    private var sensorDataRepository: SensorDataRepository? = null
    private var samsungSensorDataRepository: SamsungSensorDataRepository? = null
    private var recordingWakeLock: PowerManager.WakeLock? = null
    private var runningGpsForSession = false
    private var gpsListener: LocationListener? = null
    private var gpsGeneration = 0L
    private var gpsDistance = FreeformGpsDistanceAccumulator()
    private var movementTracker = FreeformMovementPaceTracker()
    private var stepListener: SensorEventListener? = null
    private var stepCounterLastValue: Float? = null
    /** Timestamp of the previous step-counter callback; bounds the span its delta can cover. */
    private var stepCounterLastEventTimestampMillis: Long? = null
    private var stepTrackingStarted = false
    private var gpsSessionId: UUID? = null
    private var gpsStartedElapsedMs: Long? = null
    private var gpsStoppedElapsedMs: Long? = null
    private var gpsFixObserved = false
    private var gpsLastCheckpointMs = 0L
    private var gpsCheckpointJob: Job? = null
    @Volatile private var freeformSessionId: UUID? = null
    private var calorieCheckpointJob: Job? = null
    private var lastCalorieCheckpointMs = 0L
    /**
     * Heart-rate source snapshot for the current recording. Settings changes after the start
     * attempt do not add, remove or swap collectors mid-session.
     */
    @Volatile
    private var heartRateSourcesForSession: Set<FreeformHeartRateSource> = emptySet()
    private val heartRateSelectedForSession: Boolean
        get() = heartRateSourcesForSession.isNotEmpty()
    /** Sources whose hardware/config existed when this session started. */
    @Volatile
    private var availableHeartRateSourcesForSession: Set<FreeformHeartRateSource> = emptySet()
    /** Device configs snapshotted per source, so a later phone sync cannot swap devices. */
    @Volatile
    private var externalHeartRateConfigsForSession:
        Map<FreeformHeartRateSource, ExternalHeartRateConfig> = emptyMap()
    /** Service-owned strap controllers, one per external source. */
    private val externalHeartRateControllers =
        mutableMapOf<FreeformHeartRateSource, ExternalHeartRateDeviceController>()
    /** Heart rate is the only selected source, so no sample means no recording at all. */
    @Volatile
    private var heartRateOnlyForSession = false
    /** Monotonic session zero; wall-clock changes must not corrupt intervals. */
    @Volatile
    private var calorieSessionStartElapsedNanos: Long? = null
    /** Last accepted sample clock per source; a shared clock would drop interleaved readings. */
    private val lastAcceptedHeartRateElapsedNanos =
        mutableMapOf<FreeformHeartRateSource, Long>()
    /**
     * Newest valid sample per source that arrived while the session was still preparing.
     */
    private val pendingHeartRateSamples =
        mutableMapOf<FreeformHeartRateSource, MotionSensorSample>()
    /** Set before cancelling start/stop so terminal paths never save or enqueue this session. */
    @Volatile
    private var discardRequestedForSession = false

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            ACTION_START -> beginStart()
            ACTION_STOP -> requestStop()
            ACTION_DISCARD -> requestDiscard()
            ACTION_REFRESH_HEART_RATE -> refreshHeartRateMeasurement()
            ACTION_REFRESH_STEPS -> refreshStepTrackingMeasurement()
        }
        return START_NOT_STICKY
    }

    override fun onDestroy() {
        stopAuxiliaryRecordingSources()
        val destroyedState = mutableState.value
        if (destroyedState.isActive && discardRequestedForSession) {
            startJob?.cancel()
            coordinatorStartJob?.cancel()
            stopHeartRateMeasurement()
            coordinator?.requestDiscard()
            coordinator?.discardFreeformCapture()
        } else if (destroyedState.isActive) {
            // Best-effort terminal save if the system destroys the service without ACTION_STOP.
            // Cancelling the start attempt first makes the coordinator run its own cleanup for a
            // partially created session; the NonCancellable stop then finalizes anything active.
            startJob?.cancel()
            coordinatorStartJob?.cancel()
            // Stop the collector before finalizing so no sample can arrive after the final flush.
            stopHeartRateMeasurement()
            // stopFreeformCapture persists under NonCancellable and enqueues sync itself.
            val snapshot = gpsRunSummarySnapshot()
            coordinator?.stopFreeformCapture(
                snapshot?.second,
                snapshot?.first,
                calorieTracker.estimatedCaloriesOrNull(),
                freeformSessionId,
            )
        }
        stopHeartRateMeasurement()
        releaseRecordingWakeLock()
        serviceScope.cancel()
        if (destroyedState.isActive) {
            publishServiceDestroyedState()
        }
        super.onDestroy()
    }

    private fun beginStart() {
        val current = synchronized(stateTransitionLock) { mutableState.value }
        when (current.status) {
            FreeformRecordingStatus.RECORDING -> {
                startForegroundWithNotification(current)
                acquireRecordingWakeLock()
                startHeartRateMeasurement()
                return
            }
            FreeformRecordingStatus.STARTING -> {
                // The static entry point publishes STARTING before the service receives the
                // intent, so only a duplicate ACTION_START with an attempt already running is
                // rejected here.
                if (startJob?.isActive == true) {
                    startForegroundWithNotification(current)
                    return
                }
            }
            FreeformRecordingStatus.STOPPING -> return
            else -> Unit
        }
        startJob?.cancel()
        coordinatorStartJob?.cancel()
        stopJob?.cancel()
        discardRequestedForSession = false
        // A previous attempt's collector must never feed the new session's snapshot.
        stopAuxiliaryRecordingSources()
        runningGpsForSession = FreeformSensorPreferences.isRunningGpsEnabled(applicationContext)
        gpsDistance = FreeformGpsDistanceAccumulator()
        movementTracker = FreeformMovementPaceTracker()
        gpsSessionId = null
        gpsStartedElapsedMs = null
        gpsStoppedElapsedMs = null
        gpsFixObserved = false
        gpsLastCheckpointMs = 0L
        gpsCheckpointJob = null
        freeformSessionId = null
        calorieCheckpointJob = null
        lastCalorieCheckpointMs = 0L
        stopHeartRateMeasurement()
        mutableHeartRateBpm.value = null
        mutableHeartRateBpmBySource.value = emptyMap()
        calorieSessionStartElapsedNanos = null
        val calorieProfileGeneration = synchronized(stateTransitionLock) {
            // The tracker is process-wide because the live selection is process-wide too. Reset it
            // exactly here, once for a genuinely new recording, and never on a duplicate start.
            calorieTracker.reset(profile = null)
            ++calorieProfileGenerationForSession
        }
        cyclingPowerDeviceForSession = CyclingPowerPreferences.device(applicationContext)
            .takeIf { CyclingPowerPreferences.enabled(applicationContext) }
        val selectedSensors = FreeformSensorPreferences.enabledSensors(applicationContext) +
            if (cyclingPowerDeviceForSession != null) setOf(MotionSensorType.CYCLING_POWER) else emptySet()
        val externalConfigs = FreeformExternalHeartRateSources.configured(applicationContext)
        val availableHeartRateSources = FreeformHeartRateSourceCatalog.availableSources(
            context = applicationContext,
            externalConfigs = externalConfigs,
        )
        heartRateSourcesForSession = if (MotionSensorType.HEART_RATE in selectedSensors) {
            FreeformSensorPreferences.enabledHeartRateSources(applicationContext)
        } else {
            emptySet()
        }
        availableHeartRateSourcesForSession =
            heartRateSourcesForSession intersect availableHeartRateSources
        externalHeartRateConfigsForSession = externalConfigs
            .filterKeys { it in heartRateSourcesForSession && it.isExternalDevice }
        val availableMotionSensors = MotionSensorRepository(applicationContext).availableSensors()
        heartRateOnlyForSession = heartRateSelectedForSession && cyclingPowerDeviceForSession == null &&
            selectedSensors.none { it != MotionSensorType.HEART_RATE && it in availableMotionSensors }
        lastAcceptedHeartRateElapsedNanos.clear()
        pendingHeartRateSamples.clear()
        val preferredSource = FreeformSensorPreferences.liveHeartRateSource(
            context = applicationContext,
            enabledSources = heartRateSourcesForSession,
        )
        val activeSource = chooseActiveHeartRateSource(
            enabled = heartRateSourcesForSession,
            available = availableHeartRateSourcesForSession,
            preferred = preferredSource,
        )
        mutableLiveHeartRateSource.value = activeSource
        val initialStates = heartRateSourcesForSession.associateWith { source ->
            val available = source in availableHeartRateSourcesForSession
            FreeformHeartRateSourceState(
                source = source,
                available = available,
                status = when {
                    !available -> FreeformHeartRateStatus.UNAVAILABLE
                    else -> FreeformHeartRateStatus.PREPARING
                },
                message = if (available) null else unavailableHeartRateMessage(source),
            )
        }
        synchronized(stateTransitionLock) {
            mutableState.value = FreeformRecordingState(
                status = FreeformRecordingStatus.STARTING,
                runningGpsEnabled = runningGpsForSession,
                heartRateSelected = heartRateSelectedForSession,
                heartRateSource = activeSource,
                cyclingPowerSelected = cyclingPowerDeviceForSession != null,
                heartRateSources = heartRateSourcesForSession,
                heartRateSourceStates = initialStates,
                heartRateStatus = activeSource?.let { initialStates[it]?.status }
                    ?: FreeformHeartRateStatus.INACTIVE,
                heartRateStatusMessage = activeSource?.let { initialStates[it]?.message },
            )
        }
        if (!startForegroundWithNotification(mutableState.value)) {
            failStart(FreeformCaptureFailure.START_FAILED)
            return
        }
        // An explicitly selected strap that is no longer configured must not turn into a silent
        // recording from another source. There is no fallback for a heart-rate-only session.
        if (heartRateOnlyForSession && availableHeartRateSourcesForSession.isEmpty()) {
            failStartWith(FreeformRecordingFailure.SENSORS_UNAVAILABLE)
            return
        }
        // A heart-rate-only recording cannot fall back to motion, so starting without the health
        // permission would create an empty recording. Fail before the coordinator creates a session.
        if (heartRateOnlyForSession &&
            !FreeformHeartRatePermissions.hasPermissions(
                applicationContext,
                availableHeartRateSourcesForSession,
            )
        ) {
            failStartWith(FreeformRecordingFailure.PERMISSION_REQUIRED)
            return
        }
        acquireRecordingWakeLock()
        val captureCoordinator = ensureCoordinator()
        observeCoordinator(captureCoordinator)
        startJob = serviceScope.launch {
            if (cyclingPowerDeviceForSession != null) {
                if (BleCyclingPowerSource.missingPermissions(applicationContext).isNotEmpty()) {
                    failStartWith(FreeformRecordingFailure.PERMISSION_REQUIRED)
                    return@launch
                }
                startCyclingPower()
                // A power-only session must receive a real notification before creating its writer.
                val powerOnly = !heartRateSelectedForSession &&
                    selectedSensors.none { it in availableMotionSensors }
                if (powerOnly && withTimeoutOrNull(60_000) {
                        cyclingPowerSource?.reading?.first { it != null }
                    } == null) {
                    failStartWith(FreeformRecordingFailure.NO_SAMPLES)
                    return@launch
                }
            }
            // Reading the JSON store can parse and migrate files; keep it off the service main
            // thread. It runs before collectors and capture, so the first sample already has a
            // validated profile without delaying start readiness.
            val loadedProfile = withContext(Dispatchers.IO) { loadFreeformCalorieProfile() }
            synchronized(stateTransitionLock) {
                if (calorieProfileGeneration == calorieProfileGenerationForSession) {
                    calorieTracker.updateProfile(loadedProfile)
                    val current = mutableState.value
                    if (current.status == FreeformRecordingStatus.STARTING ||
                        current.status == FreeformRecordingStatus.RECORDING
                    ) {
                        mutableState.value = current.copy(
                            calorieEstimateAvailable = loadedProfile != null,
                        )
                    }
                }
            }
            // The session must not exist while the selected sensors are still being prepared:
            // otherwise the timer and motion writer start at button press instead of readiness.
            when (prepareHeartRateBeforeCapture()) {
                FreeformHeartRatePreparationResult.PERMISSION_REQUIRED -> {
                    failStartWith(FreeformRecordingFailure.PERMISSION_REQUIRED)
                    return@launch
                }
                FreeformHeartRatePreparationResult.UNAVAILABLE -> {
                    failStartWith(FreeformRecordingFailure.SENSORS_UNAVAILABLE)
                    return@launch
                }
                FreeformHeartRatePreparationResult.NO_SAMPLES -> {
                    failStartWith(FreeformRecordingFailure.NO_SAMPLES)
                    return@launch
                }
                FreeformHeartRatePreparationResult.READY,
                FreeformHeartRatePreparationResult.TIMED_OUT -> Unit
            }
            if (!isStarting()) return@launch
            if (discardRequestedForSession) return@launch
            // Only now create the session, writer and start timestamp. The coordinator attempt is
            // assigned synchronously so a stop always has a handle if this attempt does not settle.
            val captureAttempt = captureCoordinator.startFreeformCapture(selectedSensors)
            coordinatorStartJob = captureAttempt
            completeStartAttempt(captureCoordinator, captureAttempt)
        }
    }

    /**
     * Warms the snapshotted heart-rate source without writing anything. The collector is started
     * against a coordinator with no active session, so samples are buffered rather than persisted
     * until [completeStartAttempt] creates the session.
     */
    private suspend fun prepareHeartRateBeforeCapture(): FreeformHeartRatePreparationResult {
        if (!heartRateSelectedForSession) return FreeformHeartRatePreparationResult.READY
        // Package presence does not prove the Samsung service authorizes this app or has HR.
        if (FreeformHeartRateSource.SAMSUNG_HEALTH in availableHeartRateSourcesForSession &&
            !probeSamsungHeartRate(applicationContext)) {
            availableHeartRateSourcesForSession = availableHeartRateSourcesForSession -
                FreeformHeartRateSource.SAMSUNG_HEALTH
        }
        val permittedSources = availableHeartRateSourcesForSession.filter { source ->
            FreeformHeartRatePermissions.hasPermissions(applicationContext, setOf(source))
        }.toSet()
        heartRateSourcesForSession
            .filterNot { it in permittedSources }
            .forEach { source ->
                val missingPermission = source in availableHeartRateSourcesForSession
                updateHeartRateSourceState(source) { current ->
                    current.copy(
                        available = source in availableHeartRateSourcesForSession,
                        collecting = false,
                        status = FreeformHeartRateStatus.UNAVAILABLE,
                        message = if (missingPermission) {
                            missingHeartRatePermissionMessage(source)
                        } else {
                            unavailableHeartRateMessage(source)
                        },
                    )
                }
            }
        if (permittedSources.isEmpty()) {
            return if (heartRateOnlyForSession) {
                if (availableHeartRateSourcesForSession.isEmpty()) {
                    FreeformHeartRatePreparationResult.UNAVAILABLE
                } else {
                    FreeformHeartRatePreparationResult.PERMISSION_REQUIRED
                }
            } else {
                // Motion is still recordable; every selected heart-rate source stays truthfully
                // unavailable or permission-blocked instead of being replaced by another source.
                FreeformHeartRatePreparationResult.TIMED_OUT
            }
        }
        startHeartRateMeasurement()
        val ready = awaitFreeformHeartRateReadiness(
            bpmBySource = mutableHeartRateBpmBySource,
            permittedSources = permittedSources,
            heartRateOnly = heartRateOnlyForSession,
        )
        return when {
            ready -> FreeformHeartRatePreparationResult.READY
            // Without motion there is no fallback source: fail before creating an empty session.
            heartRateOnlyForSession -> FreeformHeartRatePreparationResult.NO_SAMPLES
            // Motion is still recordable. Each selected source keeps its own truthful link status
            // while its controller retries in the background; none is reported ready.
            else -> FreeformHeartRatePreparationResult.TIMED_OUT
        }
    }

    /**
     * Waits for the single coordinator start attempt instead of sampling a conflated StateFlow.
     * The state transition is then performed atomically against STOPPING: whoever changes the
     * state away from STARTING first owns the terminal decision, so a stop can never be discarded.
     */
    private suspend fun completeStartAttempt(
        captureCoordinator: MotionCaptureCoordinator,
        captureAttempt: Job,
    ) {
        val settled = withTimeoutOrNull(START_TIMEOUT_MS) { captureAttempt.join() } != null
        if (!settled) {
            // The coordinator start is bounded by the same timeout; cancel and join so its cleanup
            // completes a partially created session instead of leaving an orphan behind.
            withTimeoutOrNull(START_CLEANUP_TIMEOUT_MS) { captureAttempt.cancelAndJoin() }
        }
        // An explicit discard owns the session from this point: never resurrect it as RECORDING
        // and never let a late start transition overwrite the discarded terminal state.
        if (discardRequestedForSession) return

        val captureUiState = captureCoordinator.uiState.value
        // If cleanup itself did not finish, this attempt is a failure even if a stale snapshot
        // still says capture is active.
        val captureEstablished = captureAttempt.isCompleted && captureUiState.isFreeformCapture
        // Preparation already established heart-rate readiness before the session existed. The
        // first warm sample is flushed now so a session cannot start with an empty HR-only stream.
        if (captureEstablished) {
            flushPendingHeartRateSamples(
                sessionStartEpochMs = captureUiState.freeformStartedAtEpochMs
                    ?: System.currentTimeMillis(),
            )
            if (heartRateOnlyForSession &&
                captureCoordinator.freeformWrittenSampleCount() <= 0
            ) {
                // The session exists but the writer has not consumed a reading yet. Wait for the
                // writer (not the chunk-flush counter, which can lag by 30 s) before publishing.
                val received = withTimeoutOrNull(HEART_RATE_ONLY_SESSION_START_TIMEOUT_MS) {
                    while (captureCoordinator.freeformWrittenSampleCount() <= 0 &&
                        !discardRequestedForSession
                    ) {
                        delay(HEART_RATE_SESSION_POLL_MS)
                    }
                    captureCoordinator.freeformWrittenSampleCount() > 0
                } == true
                if (!received) {
                    if (isStarting() && !discardRequestedForSession) {
                        runCatching { captureCoordinator.stopFreeformCapture() }
                        failStartWith(FreeformRecordingFailure.NO_SAMPLES)
                    }
                    return
                }
            }
        }

        if (captureEstablished) {
            val recordingStarted = synchronized(stateTransitionLock) {
                val current = mutableState.value
                val next = current.startingToRecording(
                    startedAtEpochMs = captureUiState.freeformStartedAtEpochMs,
                    nowEpochMs = System.currentTimeMillis(),
                )
                if (next != null) {
                    mutableState.value = next
                    freeformSessionId = captureUiState.activeSessionId
                    // A new session's monotonic zero is only meaningful once recording exists.
                    calorieSessionStartElapsedNanos = SystemClock.elapsedRealtimeNanos()
                    // Publish the RECORDING notification before releasing the lock so a stop
                    // cannot be followed by a late STARTING/RECORDING re-post.
                    startForegroundWithNotification(next)
                    true
                } else if (current.status != FreeformRecordingStatus.STOPPING) {
                    // A terminal writer already owns the state, but the coordinator may still hold
                    // an active session. Never leave it without an owner.
                    runCatching { captureCoordinator.stopFreeformCapture() }
                    false
                } else {
                    false
                }
            }
            // Never call the @Synchronized measurement entry point while holding
            // stateTransitionLock: publishHeartRateBpm takes the service monitor first and then
            // this lock, so nesting them in the opposite order would deadlock the start attempt
            // against a concurrent sensor callback. Starting after the transition is safe:
            // startHeartRateMeasurement refuses a state that a winning stop already made STOPPING,
            // and a collector it does launch is cancelled by that stop's stopHeartRateMeasurement.
            if (recordingStarted) {
                // Preparation proves availability only. Record the next real notification with
                // its original timestamps, never re-date a sample from before the session.
                startHeartRateMeasurement()
                startGpsTracking()
            }
            // When the transition did not apply, STOPPING already owns the session and its job
            // will stop and save it.
            return
        }

        val failure = captureUiState.freeformStartFailure ?: FreeformCaptureFailure.START_FAILED
        val applied = synchronized(stateTransitionLock) {
            val current = mutableState.value
            if (current.status != FreeformRecordingStatus.STARTING) {
                false
            } else {
                mutableState.value = current.copy(
                    status = FreeformRecordingStatus.FAILED,
                    startedAtEpochMs = null,
                    failure = failure.toRecordingFailure(),
                )
                true
            }
        }
        if (applied) {
            // A timed-out attempt may still hold a partially created session; the coordinator's
            // NonCancellable stop keeps it recoverable rather than orphaned.
            runCatching { captureCoordinator.stopFreeformCapture() }
            finishFailedStartTerminal()
        }
    }

    private fun requestStop() {
        if (discardRequestedForSession) return
        val captureCoordinator = coordinator
        val stoppingState = synchronized(stateTransitionLock) {
            val current = mutableState.value
            if (current.status == FreeformRecordingStatus.STOPPING && stopJob?.isActive == true) return
            // Stop is not available during preparation: the start attempt and the coordinator own
            // the session until capture is established. Ignoring the request here also covers a
            // stale notification action from an earlier revision.
            if (!current.canStopRecording) return
            // Preserve the session start even if the recording state has not published its
            // timestamp yet.
            val knownStartedAt = current.startedAtEpochMs
                ?: captureCoordinator?.uiState?.value?.freeformStartedAtEpochMs
            val next = current.toStopping(knownStartedAt) ?: return
            mutableState.value = next
            next
        }
        if (discardRequestedForSession) return
        startForegroundWithNotification(stoppingState)
        stopAuxiliaryRecordingSources()
        stopHeartRateMeasurement()

        if (captureCoordinator == null) {
            // No coordinator means no session was ever created; there is nothing to save.
            finishNoSamples()
            return
        }

        val pendingStart = startJob
        stopJob = serviceScope.launch {
            // Wait for the start attempt to make its atomic decision before deciding whether the
            // session exists. Joining the job (rather than observing uiState) cannot miss a
            // transient capture-established value.
            if (pendingStart != null && pendingStart.isActive) {
                val settled = withTimeoutOrNull(START_JOIN_TIMEOUT_MS) { pendingStart.join() } != null
                if (!settled) {
                    withTimeoutOrNull(START_CLEANUP_TIMEOUT_MS) {
                        coordinatorStartJob?.cancelAndJoin()
                    }
                    withTimeoutOrNull(START_CLEANUP_TIMEOUT_MS) { pendingStart.join() }
                }
            }
            val current = synchronized(stateTransitionLock) { mutableState.value }
            // A start failure or another terminal path already owns the outcome.
            if (current.status != FreeformRecordingStatus.STOPPING) return@launch

            val captureUiState = captureCoordinator.uiState.value
            if (captureUiState.isFreeformCapture) {
                stopCoordinatorAndFinish(
                    captureCoordinator = captureCoordinator,
                    startedAtEpochMs = captureUiState.freeformStartedAtEpochMs
                        ?: current.startedAtEpochMs,
                )
                return@launch
            }
            if (captureCoordinator.freeformRecordedSampleCount() > 0) {
                // An abnormal completion (for example a low-storage abort) already finalized the
                // session while this stop was waiting. It is a save, not a start failure.
                if (!captureCoordinator.enqueueFreeformSyncIfNotDiscarded()) return@launch
                finishSaved(
                    captureUiState.freeformStartedAtEpochMs ?: current.startedAtEpochMs
                )
                return@launch
            }
            // The session never became capturable: no data exists, so this is a start failure.
            // Best-effort cleanup also covers an attempt that established itself after the join
            // timed out.
            runCatching { captureCoordinator.stopFreeformCapture() }
            val startFailure = captureUiState.freeformStartFailure
            if (startFailure != null) {
                failStart(startFailure)
            } else {
                finishNoSamples()
            }
        }
    }

    /**
     * Explicit cancel: interrupts the current session, prevents all sync, and deletes only this
     * session's rows/files. It cannot be turned into a save by a late start/stop transition.
     */
    private fun requestDiscard() {
        discardRequestedForSession = true
        stopAuxiliaryRecordingSources()
        val captureCoordinator = coordinator
        // Publish the discard intent before cancelling anything so a stop that is already inside
        // the coordinator cannot enqueue this session for sync after we decided to discard it.
        captureCoordinator?.requestDiscard()
        val observedSessionId = captureCoordinator?.uiState?.value?.activeSessionId
        val current = synchronized(stateTransitionLock) {
            val latest = mutableState.value
            if (!latest.isActive) {
                latest
            } else {
                latest.copy(discardInProgress = true).also { mutableState.value = it }
            }
        }
        if (!current.isActive) {
            // A concurrent stop may have published SAVED just before this intent arrived. The
            // discard is still the terminal user intent, so delete the session that stop finalized
            // and complete the awaiting caller instead of leaving it to time out.
            // A new service instance can receive this intent after the stopping instance called
            // stopSelf; create a coordinator so it can still reach the finalized session id.
            val cleanupCoordinator = captureCoordinator ?: ensureCoordinator()
            discardJob?.cancel()
            discardJob = serviceScope.launch {
                val discarded =
                    cleanupCoordinator.discardFreeformCaptureAndAwaitFinalization(observedSessionId)
                finishDiscarded(discarded)
            }
            return
        }
        startForegroundWithNotification(current)
        stopHeartRateMeasurement()
        startJob?.cancel()
        stopJob?.cancel()
        discardJob?.cancel()
        discardJob = serviceScope.launch {
            coordinatorStartJob?.let { attempt ->
                withTimeoutOrNull(START_CLEANUP_TIMEOUT_MS) { attempt.cancelAndJoin() }
            }
            val discarded =
                captureCoordinator?.discardFreeformCaptureAndAwaitFinalization(observedSessionId)
                    ?: true
            finishDiscarded(discarded)
        }
    }

    private fun finishDiscarded(success: Boolean) {
        stopAuxiliaryRecordingSources()
        stopHeartRateMeasurement()
        // Buffered warm-up readings belong to the discarded session and must never leak into the
        // next recording.
        synchronized(this) { pendingHeartRateSamples.clear() }
        releaseRecordingWakeLock()
        synchronized(stateTransitionLock) {
            mutableState.value = if (success) {
                FreeformRecordingState(
                    status = FreeformRecordingStatus.IDLE,
                    discarded = true,
                )
            } else {
                FreeformRecordingState(
                    status = FreeformRecordingStatus.FAILED,
                    failure = FreeformRecordingFailure.STOP_FAILED,
                )
            }
        }
        if (!success) {
            // Keep the coordinator and foreground service alive so the discard can be retried;
            // stopping here would lose the only handle able to delete this session.
            completeDiscard(false)
            return
        }
        FreeformRecordingNotifications.cancel(this)
        stopForeground(STOP_FOREGROUND_REMOVE)
        completeDiscard(success)
        stopSelf()
    }

    private suspend fun stopCoordinatorAndFinish(
        captureCoordinator: MotionCaptureCoordinator,
        startedAtEpochMs: Long?,
    ) {
        // An explicit discard may have arrived while this stop was waiting for start/finalization.
        // The discard job owns the terminal transition from then on.
        if (discardRequestedForSession) return
        // This suspend stop includes chunk compression and segment-reference reconciliation.
        // SAVED must not be published until that finalization has completed. The coordinator runs
        // this under NonCancellable, so wrapping it in a timeout could only cancel the waiter after
        // the save succeeded and misreport STOP_FAILED. Wait for the actual result instead.
        gpsCheckpointJob?.join()
        calorieCheckpointJob?.join()
        val gpsSummary = gpsRunSummarySnapshot()
        val gpsSaved = gpsSummary == null || runCatching {
            captureCoordinator.checkpointFreeformRunSummary(
                gpsSummary.second.totalDistanceMeters,
                gpsSummary.second.durationMillis,
                gpsSummary.first,
                gpsSummary.second.movingDurationMillis,
                gpsSummary.second.movementSource,
                gpsSummary.second.movingDistanceMeters,
            )
        }.onFailure { Log.e(TAG, "Unable to save freeform GPS summary", it) }.getOrDefault(false)
        val calories = calorieTracker.estimatedCaloriesOrNull()
        val sessionId = freeformSessionId
        val caloriesSaved = calories == null || (sessionId != null && runCatching {
            captureCoordinator.checkpointFreeformCalories(calories, sessionId)
        }.onFailure { Log.e(TAG, "Unable to save freeform calories", it) }.getOrDefault(false))
        val finalized = gpsSaved && caloriesSaved && captureCoordinator.stopFreeformCaptureAndAwaitFinalization()
        // Cancellation of the stop waiter is not enough here: finalization runs NonCancellable, so
        // re-check the discard intent before scheduling sync or publishing a terminal outcome.
        if (discardRequestedForSession) return
        if (!finalized) {
            Log.e(TAG, "Freeform recording did not finalize")
            releaseRecordingWakeLock()
            val retryState = synchronized(stateTransitionLock) {
                val current = mutableState.value
                if (!current.canPublishTerminalOutcome(discardRequestedForSession)) {
                    null
                } else {
                    current.copy(
                        status = FreeformRecordingStatus.FAILED,
                        failure = FreeformRecordingFailure.STOP_FAILED,
                    ).also { mutableState.value = it }
                }
            }
            if (retryState == null) return
            // Keep the foreground service alive so the notification's stop action can retry.
            startForegroundWithNotification(retryState)
            return
        }
        if (captureCoordinator.freeformRecordedSampleCount() <= 0) {
            // The session contained no samples and was stored as ABANDONED, never as a saved
            // recording. Report that truthfully instead of claiming a successful empty save.
            finishNoSamples()
            return
        }
        // The coordinator enqueues sync itself; this second enqueue covers sessions whose
        // completion arrived through an unexpected stop path.
        if (!captureCoordinator.enqueueFreeformSyncIfNotDiscarded()) return
        finishSaved(startedAtEpochMs)
    }

    private fun failStart(failure: FreeformCaptureFailure?) {
        Log.e(TAG, "Freeform recording failed to start: $failure")
        failStartWith(failure.toRecordingFailure())
    }

    private fun failStartWith(failure: FreeformRecordingFailure) {
        Log.e(TAG, "Freeform recording failed to start: $failure")
        // An explicit discard is the terminal intent; the discard job cleans up and publishes it.
        if (discardRequestedForSession) return
        val applied = synchronized(stateTransitionLock) {
            val current = mutableState.value
            if (discardRequestedForSession ||
                (
                    current.status != FreeformRecordingStatus.STOPPING &&
                        current.status != FreeformRecordingStatus.STARTING
                    )
            ) {
                false
            } else {
                mutableState.value = current.copy(
                    status = FreeformRecordingStatus.FAILED,
                    startedAtEpochMs = null,
                    failure = failure,
                )
                true
            }
        }
        if (!applied) return
        finishFailedStartTerminal()
    }

    private fun finishFailedStartTerminal() {
        stopAuxiliaryRecordingSources()
        stopHeartRateMeasurement()
        releaseRecordingWakeLock()
        FreeformRecordingNotifications.cancel(this)
        stopForeground(STOP_FOREGROUND_REMOVE)
        stopSelf()
    }

    private fun finishSaved(startedAtEpochMs: Long? = null) {
        stopAuxiliaryRecordingSources()
        val startedAt = startedAtEpochMs ?: mutableState.value.startedAtEpochMs
        stopHeartRateMeasurement()
        releaseRecordingWakeLock()
        val applied = synchronized(stateTransitionLock) {
            val current = mutableState.value
            if (!current.canPublishTerminalOutcome(discardRequestedForSession)) {
                false
            } else {
                mutableState.value = FreeformRecordingState(
                    status = FreeformRecordingStatus.SAVED,
                    lastSavedStartedAtEpochMs = startedAt,
                    lastSavedSessionId = freeformSessionId,
                )
                true
            }
        }
        if (!applied) return
        FreeformRecordingNotifications.cancel(this)
        stopForeground(STOP_FOREGROUND_REMOVE)
        stopSelf()
    }

    private fun finishNoSamples() {
        stopAuxiliaryRecordingSources()
        stopHeartRateMeasurement()
        releaseRecordingWakeLock()
        val applied = synchronized(stateTransitionLock) {
            val current = mutableState.value
            if (!current.canPublishTerminalOutcome(discardRequestedForSession)) {
                false
            } else {
                mutableState.value = FreeformRecordingState(
                    status = FreeformRecordingStatus.FAILED,
                    failure = FreeformRecordingFailure.NO_SAMPLES,
                )
                true
            }
        }
        if (!applied) return
        FreeformRecordingNotifications.cancel(this)
        stopForeground(STOP_FOREGROUND_REMOVE)
        stopSelf()
    }

    private fun isStarting(): Boolean =
        synchronized(stateTransitionLock) {
            mutableState.value.status == FreeformRecordingStatus.STARTING
        }

    /**
     * The service was destroyed without a normal terminal transition. Leave a non-active state so
     * the process-wide UI can start another recording instead of remaining stuck on a dead service.
     * Never publish SAVED here: finalization was only requested, not awaited, so claiming a save
     * would race the background stop.
     */
    private fun publishServiceDestroyedState() {
        synchronized(stateTransitionLock) {
            val current = mutableState.value
            if (!current.isActive) return
            mutableState.value = FreeformRecordingState(
                status = FreeformRecordingStatus.FAILED,
                failure = FreeformRecordingFailure.INTERRUPTED,
            )
        }
    }

    private fun observeCoordinator(captureCoordinator: MotionCaptureCoordinator) {
        if (observingCoordinator) return
        observingCoordinator = true
        serviceScope.launch {
            captureCoordinator.uiState.collect { uiState ->
                val current = mutableState.value
                if (current.status != FreeformRecordingStatus.RECORDING) return@collect
                // The discard job owns the terminal transition and the cleanup. Reacting to the
                // coordinator's isFreeformCapture=false here would publish a bogus NO_SAMPLES /
                // SAVED (and stopSelf) while the explicit discard is still deleting the session.
                if (current.discardInProgress || discardRequestedForSession) return@collect
                // The stop job alone owns the normal terminal transition.
                if (stopJob?.isActive == true) return@collect
                if (uiState.isFreeformCapture) return@collect

                // Low-storage abort or another unexpected completion: keep the captured data
                // and make sure the phone sync is scheduled.
                val hadSamples = captureCoordinator.freeformRecordedSampleCount() > 0
                if (hadSamples && !captureCoordinator.enqueueFreeformSyncIfNotDiscarded()) {
                    return@collect
                }
                stopAuxiliaryRecordingSources()
                stopHeartRateMeasurement()
                releaseRecordingWakeLock()
                synchronized(stateTransitionLock) {
                    val latest = mutableState.value
                    if (latest.status != FreeformRecordingStatus.RECORDING ||
                        !latest.canPublishTerminalOutcome(discardRequestedForSession)
                    ) {
                        return@collect
                    }
                    if (hadSamples) {
                        FreeformRecordingState(
                            status = FreeformRecordingStatus.SAVED,
                            lastSavedStartedAtEpochMs = latest.startedAtEpochMs,
                            lastSavedSessionId = freeformSessionId,
                            failure = FreeformRecordingFailure.INTERRUPTED,
                        ).also { mutableState.value = it }
                    } else {
                        FreeformRecordingState(
                            status = FreeformRecordingStatus.FAILED,
                            failure = FreeformRecordingFailure.NO_SAMPLES,
                        ).also { mutableState.value = it }
                    }
                }
                FreeformRecordingNotifications.cancel(this@FreeformRecordingService)
                stopForeground(STOP_FOREGROUND_REMOVE)
                stopSelf()
            }
        }
    }

    private fun ensureCoordinator(): MotionCaptureCoordinator {
        coordinator?.let { return it }
        val appContext = applicationContext
        val created = MotionCaptureCoordinator(
            context = appContext,
            appDatabase = AppDatabase.getDatabase(appContext),
            sensorRepository = MotionSensorRepository(appContext),
            scope = serviceScope,
            activeWorkoutHistoryIdProvider = { null },
            appVersionProvider = {
                runCatching {
                    val packageInfo = appContext.packageManager.getPackageInfo(appContext.packageName, 0)
                    packageInfo.versionName ?: packageInfo.longVersionCode.toString()
                }.getOrDefault("unknown")
            },
        )
        coordinator = created
        return created
    }

    /**
     * Heart rate is owned by the recording service, so it keeps measuring while the user leaves
     * the page and stops exactly with the recording. The partial wake lock keeps sensor callbacks
     * flowing after the screen times out; [ScreenWakeService] only holds a screen lock while the
     * recording page is on-screen. The source is the one snapshotted by [beginStart]; changing
     * settings while a recording is active affects the next session, never this listener.
     */
    @OptIn(ExperimentalCoroutinesApi::class)
    @Synchronized
    private fun startHeartRateMeasurement() {
        if (!heartRateSelectedForSession) {
            // Heart rate was disabled for this recording: never register a collector, display a
            // chart, or ask for a body-sensor permission for it.
            stopHeartRateMeasurement()
            return
        }
        if (mutableState.value.status != FreeformRecordingStatus.STARTING &&
            mutableState.value.status != FreeformRecordingStatus.RECORDING
        ) {
            return
        }
        acquireRecordingWakeLock()
        heartRateSourcesForSession.forEach { source ->
            if (heartRateJobs[source]?.isActive == true) return@forEach
            if (source !in availableHeartRateSourcesForSession) {
                updateHeartRateSourceState(source) { current ->
                    current.copy(
                        available = false,
                        collecting = false,
                        status = FreeformHeartRateStatus.UNAVAILABLE,
                        message = unavailableHeartRateMessage(source),
                    )
                }
                return@forEach
            }
            if (!FreeformHeartRatePermissions.hasPermissions(applicationContext, setOf(source))) {
                // A denied permission keeps this collector off; another enabled source is never
                // relabeled as if it were this one.
                updateHeartRateSourceState(source) { current ->
                    current.copy(
                        collecting = false,
                        status = FreeformHeartRateStatus.UNAVAILABLE,
                        message = missingHeartRatePermissionMessage(source),
                    )
                }
                return@forEach
            }
            startHeartRateMeasurement(source)
        }
    }

    @OptIn(ExperimentalCoroutinesApi::class)
    @Synchronized
    private fun startHeartRateMeasurement(source: FreeformHeartRateSource) {
        if (source.isExternalDevice) {
            startExternalHeartRateMeasurement(source)
            return
        }
        val appContext = applicationContext
        val collectorGeneration = nextCollectorGeneration(source)
        updateHeartRateSourceState(source) { current ->
            current.copy(
                collecting = true,
                status = FreeformHeartRateStatus.PREPARING,
                message = null,
            )
        }
        heartRateJobs[source] = serviceScope.launch {
            // Samsung timestamps are epoch milliseconds; the capture format needs the elapsed
            // realtime base. One anchor per collector keeps both paths on the same time base.
            val timeBase = HeartRateTimeBase(
                epochAtAnchorMs = System.currentTimeMillis(),
                elapsedAtAnchorNanos = SystemClock.elapsedRealtimeNanos(),
            )
            try {
                while (heartRateSelectedForSession) {
                    val heartRateFlow = when (source) {
                        FreeformHeartRateSource.WATCH_SENSOR ->
                            sensorRepository(appContext).heartBeatMeasureFlow()
                        FreeformHeartRateSource.SAMSUNG_HEALTH ->
                            samsungRepository(appContext).heartBeatMeasureFlow()
                        FreeformHeartRateSource.POLAR_BLE,
                        FreeformHeartRateSource.WHOOP_BLE -> return@launch
                    }
                    try {
                        heartRateFlow.collect { sample ->
                            if (FreeformHeartRateSampleMapper.isUsableReading(sample)) {
                                publishHeartRateBpm(source, sample.bpm)
                            }
                            val accepted = FreeformHeartRateSampleMapper.toSample(
                                sample = sample,
                                source = source,
                                timeBase = timeBase,
                                arrivalEpochMs = System.currentTimeMillis(),
                                arrivalElapsedNanos = SystemClock.elapsedRealtimeNanos(),
                                previousElapsedNanos = lastAcceptedHeartRateElapsedNanos[source],
                            ) ?: return@collect
                            // Only a sample actually accepted by the capture session counts as
                            // recorded; preparation buffers the first one until the session exists.
                            submitOrBufferHeartRateSample(source, accepted)
                        }
                        // A normal completion means the source has no sensor to offer. Samsung
                        // also ends this way on a missing permission or a rejected SDK policy, so
                        // say so instead of leaving the source "preparing".
                        reportSamsungHeartRateFailure(source, collectorGeneration)
                        break
                    } catch (exception: CancellationException) {
                        throw exception
                    } catch (exception: Exception) {
                        Log.e(TAG, "Freeform heart-rate measurement stopped", exception)
                        reportSamsungHeartRateFailure(source, collectorGeneration)
                        delay(HEART_RATE_RETRY_MS)
                    }
                }
            } finally {
                // A replacement collector may already own the flag; only the collector that
                // started with this generation may clear it.
                withContext(NonCancellable) {
                    clearHeartRateCollectingIfCurrent(source, collectorGeneration)
                }
            }
        }
    }

    /**
     * Starts the service-owned Polar/WHOOP controller. The same [controller.samples] stream feeds
     * the live BPM state and the coordinator, so the UI and the persisted motion-session samples
     * can never come from different devices or sessions.
     */
    @Synchronized
    private fun startExternalHeartRateMeasurement(sessionSource: FreeformHeartRateSource) {
        val config = externalHeartRateConfigsForSession[sessionSource] ?: run {
            updateHeartRateSourceState(sessionSource) { current ->
                current.copy(
                    collecting = false,
                    status = FreeformHeartRateStatus.UNAVAILABLE,
                    message = unavailableHeartRateMessage(sessionSource),
                )
            }
            return
        }
        val controller = when (sessionSource) {
            FreeformHeartRateSource.POLAR_BLE -> PolarViewModel()
            FreeformHeartRateSource.WHOOP_BLE -> WhoopHeartRateViewModel()
            else -> return
        }
        externalHeartRateControllers[sessionSource] = controller
        val collectorGeneration = nextCollectorGeneration(sessionSource)
        updateHeartRateSourceState(sessionSource) { current ->
            current.copy(
                collecting = true,
                status = FreeformHeartRateStatus.CONNECTING,
                message = null,
            )
        }
        heartRateJobs[sessionSource] = serviceScope.launch {
            try {
                coroutineScope {
                    val samplesJob = launch {
                        controller.samples.collect { sample ->
                            onExternalHeartRateSample(
                                source = sessionSource,
                                sample = sample,
                                collectorGeneration = collectorGeneration,
                            )
                        }
                    }
                    withContext(Dispatchers.Main.immediate) {
                        controller.initialize(applicationContext, config)
                        if (heartRateSelectedForSession) {
                            controller.connectToDevice()
                        }
                    }
                    launch {
                        superviseExternalHeartRateConnection(
                            controller = controller,
                            source = sessionSource,
                            collectorGeneration = collectorGeneration,
                        )
                    }
                    samplesJob.join()
                }
            } catch (cancellation: CancellationException) {
                throw cancellation
            } catch (exception: Exception) {
                Log.e(TAG, "Freeform external heart-rate measurement stopped", exception)
            } finally {
                // A replacement collector may already own the flag; only the collector that
                // started with this generation may clear it.
                withContext(NonCancellable) {
                    clearHeartRateCollectingIfCurrent(sessionSource, collectorGeneration)
                }
            }
        }
    }

    private fun onExternalHeartRateSample(
        source: FreeformHeartRateSource,
        sample: ExternalHrSample,
        collectorGeneration: Long,
    ) {
        if (collectorGeneration != heartRateCollectorGenerations[source] ||
            !heartRateSelectedForSession
        ) {
            return
        }
        if (!FreeformExternalHeartRateSampleMapper.isUsableReading(sample.bpm)) {
            return
        }
        publishHeartRateBpm(source, sample.bpm)
        val accepted = FreeformExternalHeartRateSampleMapper.toSample(
            sample = sample,
            source = source,
            arrivalEpochMs = System.currentTimeMillis(),
            arrivalElapsedNanos = SystemClock.elapsedRealtimeNanos(),
            previousElapsedNanos = lastAcceptedHeartRateElapsedNanos[source],
        ) ?: return
        // Only a sample actually accepted by the capture session counts as recorded.
        submitOrBufferHeartRateSample(source, accepted)
    }

    @Synchronized
    private fun submitOrBufferHeartRateSample(
        source: FreeformHeartRateSource,
        sample: MotionSensorSample,
    ) {
        if (coordinator?.submitFreeformHeartRateSample(sample) == true) {
            lastAcceptedHeartRateElapsedNanos[source] = sample.elapsedRealtimeNanos
            pendingHeartRateSamples.remove(source)
        } else {
            // Preparation runs without a session; keep the newest reading so the session starts
            // with real data instead of waiting for the next notification.
            pendingHeartRateSamples[source] = sample
        }
    }

    @Synchronized
    private fun flushPendingHeartRateSamples(sessionStartEpochMs: Long) {
        pendingHeartRateSamples.forEach { (source, buffered) ->
            // A warm-up reading must not claim to predate the session it belongs to.
            val pending = clampWarmUpSampleToSessionStart(
                sample = buffered,
                sessionStartEpochMs = sessionStartEpochMs,
                nowElapsedNanos = SystemClock.elapsedRealtimeNanos(),
            )
            if (coordinator?.submitFreeformHeartRateSample(pending) == true) {
                lastAcceptedHeartRateElapsedNanos[source] = pending.elapsedRealtimeNanos
            }
        }
        pendingHeartRateSamples.clear()
    }

    /**
     * The controller retries links that were established once. This supervisor additionally
     * retries an initial connection that never came up, so a strap that was off at start can still
     * join the session; it never substitutes a different heart-rate source.
     */
    private suspend fun superviseExternalHeartRateConnection(
        controller: ExternalHeartRateDeviceController,
        source: FreeformHeartRateSource,
        collectorGeneration: Long,
    ) {
        var retryDelayMs = HEART_RATE_RETRY_MS
        while (coroutineContext.isActive &&
            heartRateSelectedForSession &&
            collectorGeneration == heartRateCollectorGenerations[source]
        ) {
            val state = controller.connectionState.value
            when (state) {
                is ExternalHeartRateConnectionState.MissingConfiguration -> {
                    // The config disappeared or is unusable: stop claiming a collector.
                    updateHeartRateSourceState(source) { current ->
                        current.copy(
                            collecting = false,
                            status = FreeformHeartRateStatus.UNAVAILABLE,
                            message = state.message,
                        )
                    }
                    return
                }
                is ExternalHeartRateConnectionState.Error -> {
                    updateHeartRateSourceState(source) { current ->
                        current.copy(
                            status = FreeformHeartRateStatus.DISCONNECTED,
                            message = state.message,
                        )
                    }
                    if (!controller.hasEverConnectedThisSession.value) {
                        // A manual reconnect or an SDK state change supersedes this retry.
                        val changed = withTimeoutOrNull(retryDelayMs) {
                            controller.connectionState.first { it != state }
                        }
                        if (changed != null) continue
                        retryDelayMs = minOf(
                            retryDelayMs * 2,
                            HEART_RATE_INITIAL_RETRY_MAX_DELAY_MS,
                        )
                        if (heartRateSelectedForSession &&
                            collectorGeneration == heartRateCollectorGenerations[source]
                        ) {
                            if (controller.connectionState.value == state &&
                                !controller.hasEverConnectedThisSession.value
                            ) {
                                controller.retryConnection()
                            }
                        }
                        continue
                    }
                }
                is ExternalHeartRateConnectionState.Connecting ->
                    updateHeartRateSourceState(source) { current ->
                        current.copy(
                            status = FreeformHeartRateStatus.CONNECTING,
                            message = state.message,
                        )
                    }
                is ExternalHeartRateConnectionState.Connected ->
                    // Subscribed but not yet streaming; keep the UI from claiming live data.
                    updateHeartRateSourceState(source) { current ->
                        current.copy(
                            status = FreeformHeartRateStatus.CONNECTING,
                            message = state.message,
                        )
                    }
                is ExternalHeartRateConnectionState.Streaming ->
                    updateHeartRateSourceState(source) { current ->
                        current.copy(
                            status = FreeformHeartRateStatus.STREAMING,
                            message = state.message,
                        )
                    }
                is ExternalHeartRateConnectionState.Skipped -> return
                ExternalHeartRateConnectionState.Idle -> Unit
            }
            controller.connectionState.first { it != state }
        }
    }

    @Synchronized
    private fun stopHeartRateMeasurement() {
        // Invalidate the collector's generation before cancelling so its delayed finally block
        // cannot clear a newer collector's state.
        val trackedSources = heartRateJobs.keys + heartRateCollectorGenerations.keys
        trackedSources.forEach { source ->
            heartRateCollectorGenerations[source] =
                (heartRateCollectorGenerations[source] ?: 0L) + 1L
        }
        heartRateJobs.values.forEach { it.cancel() }
        heartRateJobs.clear()
        // The controller owns BLE/GATT resources even after its coroutine is cancelled, so close
        // it explicitly when the recording service stops or replaces the collector.
        externalHeartRateControllers.values.forEach { controller ->
            runCatching { controller.close() }
        }
        externalHeartRateControllers.clear()
        mutableHeartRateBpm.value = null
        mutableHeartRateBpmBySource.value = emptyMap()
        updateAllHeartRateCollecting(false)
        updateCalorieTracking()
    }

    @Synchronized
    private fun reportSamsungHeartRateFailure(
        source: FreeformHeartRateSource,
        collectorGeneration: Long,
    ) {
        if (source != FreeformHeartRateSource.SAMSUNG_HEALTH ||
            heartRateCollectorGenerations[source] != collectorGeneration
        ) {
            return
        }
        updateHeartRateSourceState(source) { current ->
            current.copy(
                status = FreeformHeartRateStatus.UNAVAILABLE,
                message = getString(R.string.wear_freeform_samsung_no_data),
            )
        }
    }

    private fun clearHeartRateCollectingIfCurrent(
        source: FreeformHeartRateSource,
        collectorGeneration: Long,
    ) {
        if (heartRateCollectorGenerations[source] == collectorGeneration) {
            updateHeartRateSourceState(source) { current ->
                current.copy(collecting = false)
            }
        }
    }

    @Synchronized
    private fun nextCollectorGeneration(source: FreeformHeartRateSource): Long {
        val next = (heartRateCollectorGenerations[source] ?: 0L) + 1L
        heartRateCollectorGenerations[source] = next
        return next
    }

    @Synchronized
    private fun publishHeartRateBpm(source: FreeformHeartRateSource, bpm: Int) {
        val updated = mutableHeartRateBpmBySource.value + (source to bpm)
        mutableHeartRateBpmBySource.value = updated
        updateHeartRateSourceState(source) { current ->
            current.copy(
                bpm = bpm,
                hasProducedSample = true,
                status = FreeformHeartRateStatus.STREAMING,
            )
        }
        publishLiveHeartRateBpm()
        val fedCalories = synchronized(stateTransitionLock) {
            val current = mutableState.value
            val sessionStartNanos = calorieSessionStartElapsedNanos
            // The companion selection path can switch the selected source between two samples.
            // Only the source that is selected right now may be charged; a late reading from the
            // previous stream must not extend its interval under the old selection.
            if (sessionStartNanos == null ||
                current.status != FreeformRecordingStatus.RECORDING ||
                source != current.heartRateSource
            ) {
                false
            } else {
                val elapsedMillis =
                    (SystemClock.elapsedRealtimeNanos() - sessionStartNanos) / 1_000_000L
                calorieTracker.onSample(source, bpm, elapsedMillis.coerceAtLeast(0L))
                true
            }
        }
        if (fedCalories) {
            publishCalorieState()
            checkpointCaloriesIfDue()
        }
    }

    private fun checkpointCaloriesIfDue() {
        val now = SystemClock.elapsedRealtime()
        val calories = calorieTracker.estimatedCaloriesOrNull() ?: return
        val owner = coordinator ?: return
        val sessionId = freeformSessionId ?: return
        if (now - lastCalorieCheckpointMs < 30_000L || calorieCheckpointJob?.isActive == true) return
        lastCalorieCheckpointMs = now
        calorieCheckpointJob = serviceScope.launch {
            runCatching { owner.checkpointFreeformCalories(calories, sessionId) }
                .onFailure { Log.e(TAG, "Unable to checkpoint freeform calories", it) }
        }
    }

    private fun publishLiveHeartRateBpm() {
        val active = mutableLiveHeartRateSource.value
        mutableHeartRateBpm.value = active?.let { mutableHeartRateBpmBySource.value[it] }
    }

    private fun updateAllHeartRateCollecting(collecting: Boolean) {
        mutableState.update { current ->
            if (current.status != FreeformRecordingStatus.STARTING &&
                current.status != FreeformRecordingStatus.RECORDING
            ) {
                return@update current
            }
            val updatedStates = current.heartRateSourceStates.mapValues { (_, state) ->
                state.copy(collecting = collecting)
            }
            current.copy(
                heartRateCollecting = collecting,
                heartRateSourceStates = updatedStates,
            )
        }
    }

    private fun updateHeartRateSourceState(
        source: FreeformHeartRateSource,
        transform: (FreeformHeartRateSourceState) -> FreeformHeartRateSourceState,
    ) {
        mutableState.update { current ->
            current.withHeartRateSourceStateUpdate(
                source = source,
                bpmBySource = mutableHeartRateBpmBySource.value,
                preferredSource = mutableLiveHeartRateSource.value,
                transform = transform,
            )?.also { updated ->
                mutableLiveHeartRateSource.value = updated.heartRateSource
            } ?: current
        }
        publishLiveHeartRateBpm()
        updateCalorieTracking()
    }

    /**
     * Keeps the tracker aligned with the single selected source. A selection
     * change or any non-streaming state preserves the total and clears the
     * interval baseline before another source can be charged.
     */
    private fun updateCalorieTracking() {
        synchronized(stateTransitionLock) {
            val current = mutableState.value
            calorieTracker.onSelectionChanged(
                source = current.heartRateSource,
                isStreaming = current.isCalorieSourceStreaming(),
            )
        }
        publishCalorieState()
    }

    private fun publishCalorieState() {
        mutableState.update { current ->
            if (current.status != FreeformRecordingStatus.RECORDING) {
                current
            } else {
                current.copy(
                    caloriesKcal = calorieTracker.caloriesKcal,
                    caloriesPerMinute = calorieTracker.caloriesPerMinute,
                )
            }
        }
    }

    /**
     * Snapshots the active profile once per session. Missing or unusable inputs
     * yield null, and the tracker then reports zero instead of inventing values.
     */
    private fun loadFreeformCalorieProfile(): FreeformCalorieProfile? = runCatching {
        val store = WorkoutStoreRepository.forActiveProfile(applicationContext).getWorkoutStore()
        buildFreeformCalorieProfile(
            weightKg = store.weightKg,
            birthDateYear = store.birthDateYear,
            currentYear = Calendar.getInstance().get(Calendar.YEAR),
            female = store.sex,
            vo2MaxMlKgMin = store.estimatedVo2MaxMlKgMin,
            measuredMaxHeartRate = store.measuredMaxHeartRate,
            restingHeartRate = store.restingHeartRate,
        )
    }.getOrNull()

    private fun unavailableHeartRateMessage(source: FreeformHeartRateSource): String {
        // Samsung's own message also names the way back to another source.
        if (source == FreeformHeartRateSource.SAMSUNG_HEALTH) {
            return getString(R.string.wear_freeform_samsung_unavailable)
        }
        val sourceLabel = source.toHeartRateSource().displayName()
        return if (source.isExternalDevice) {
            getString(R.string.wear_hr_configure_source_first, sourceLabel)
        } else {
            getString(R.string.wear_freeform_hr_source_unavailable, sourceLabel)
        }
    }

    private fun missingHeartRatePermissionMessage(source: FreeformHeartRateSource): String =
        if (source.isExternalDevice) {
            getString(R.string.wear_freeform_hr_bluetooth_permission_required)
        } else {
            getString(R.string.wear_freeform_hr_permission_required)
        }

    private fun samsungRepository(context: Context): SamsungSensorDataRepository =
        samsungSensorDataRepository ?: SamsungSensorDataRepository(context).also {
            samsungSensorDataRepository = it
        }

    private fun sensorRepository(context: Context): SensorDataRepository =
        sensorDataRepository ?: SensorDataRepository(context).also {
            sensorDataRepository = it
        }

    private fun acquireRecordingWakeLock() {
        if (recordingWakeLock?.isHeld == true) return
        val wakeLock = getSystemService<PowerManager>()?.newWakeLock(
            PowerManager.PARTIAL_WAKE_LOCK,
            "$TAG:Capture"
        ) ?: return
        wakeLock.setReferenceCounted(false)
        wakeLock.acquire()
        recordingWakeLock = wakeLock
    }

    /** Released on every terminal path and in [onDestroy] so stopping never leaks the lock. */
    private fun releaseRecordingWakeLock() {
        recordingWakeLock?.let { wakeLock ->
            if (wakeLock.isHeld) wakeLock.release()
        }
        recordingWakeLock = null
    }

    @Synchronized
    private fun startGpsTracking() {
        if (!runningGpsForSession || gpsListener != null ||
            mutableState.value.status != FreeformRecordingStatus.RECORDING ||
            ContextCompat.checkSelfPermission(this, Manifest.permission.ACCESS_FINE_LOCATION) !=
            PackageManager.PERMISSION_GRANTED
        ) return
        val manager = getSystemService<LocationManager>() ?: return
        gpsSessionId = coordinator?.uiState?.value?.activeSessionId ?: return
        gpsStartedElapsedMs = calorieSessionStartElapsedNanos?.div(1_000_000L)
            ?: SystemClock.elapsedRealtime()
        startStepTracking()
        val generation = ++gpsGeneration
        val listener = LocationListener { location ->
            synchronized(this) {
                if (generation != gpsGeneration ||
                    mutableState.value.status != FreeformRecordingStatus.RECORDING
                ) return@synchronized
                val fix = GpsFix(
                    timestampMillis = location.elapsedRealtimeNanos / 1_000_000L,
                    latitudeDegrees = location.latitude,
                    longitudeDegrees = location.longitude,
                    accuracyMeters = if (location.hasAccuracy()) location.accuracy.toDouble() else null,
                )
                val result = gpsDistance.accept(
                    fix,
                    nowMillis = SystemClock.elapsedRealtime(),
                )
                if (result is GpsFixResult.Accepted) {
                    gpsFixObserved = true
                    movementTracker.onAcceptedFix(fix, result)
                    publishLiveMovementMetricsLocked(result.totalMeters)
                    val now = SystemClock.elapsedRealtime()
                    val owner = coordinator
                    val sessionId = gpsSessionId
                    val start = gpsStartedElapsedMs
                    if (owner != null && sessionId != null && start != null &&
                        now - gpsLastCheckpointMs >= 10_000L && gpsCheckpointJob?.isActive != true
                    ) {
                        gpsLastCheckpointMs = now
                        val duration = (now - start).coerceAtLeast(0L)
                        val distance = result.totalMeters
                        val movingDuration = movementTracker.movingDurationMillisOrNull
                        val movementSource = movementTracker.movementSourceId
                        val movingDistance = movementTracker.supportedDistanceMetersOrNull
                        gpsCheckpointJob = serviceScope.launch {
                            runCatching {
                                owner.checkpointFreeformRunSummary(
                                    distance,
                                    duration,
                                    sessionId,
                                    movingDuration,
                                    movementSource,
                                    movingDistance,
                                )
                            }.onFailure { Log.e(TAG, "Unable to checkpoint freeform GPS", it) }
                        }
                    }
                }
            }
        }
        runCatching {
            manager.requestLocationUpdates(LocationManager.GPS_PROVIDER, 1_000L, 0f, listener, Looper.getMainLooper())
            gpsListener = listener
        }.onFailure { Log.w(TAG, "Unable to start freeform GPS", it) }
    }

    /**
     * Registers the lowest-power hardware step signal available. Step detector events carry one
     * timestamp per step; step counter fallback emits cumulative values whose positive deltas are
     * treated as step events. ACTIVITY_RECOGNITION is required on API 29+; when it is missing or
     * the watch has no step sensor, the tracker is marked unavailable and the UI shows an
     * unavailable pace rather than substituting GPS-only motion or total session time.
     */
    @Synchronized
    private fun startStepTracking() {
        if (stepTrackingStarted) return
        stepTrackingStarted = true
        val manager = getSystemService<SensorManager>()
        if (manager == null) {
            movementTracker.setStepSource(FreeformStepSourceStatus.SENSOR_UNAVAILABLE)
            return
        }
        val detector = manager.getDefaultSensor(Sensor.TYPE_STEP_DETECTOR)
        val counter = manager.getDefaultSensor(Sensor.TYPE_STEP_COUNTER)
        val sensor = detector ?: counter
        if (sensor == null) {
            movementTracker.setStepSource(FreeformStepSourceStatus.SENSOR_UNAVAILABLE)
            return
        }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q &&
            ContextCompat.checkSelfPermission(this, Manifest.permission.ACTIVITY_RECOGNITION) !=
            PackageManager.PERMISSION_GRANTED
        ) {
            movementTracker.setStepSource(FreeformStepSourceStatus.PERMISSION_DENIED)
            return
        }
        val usingDetector = detector != null
        movementTracker.setStepSource(
            if (usingDetector) FreeformStepSourceStatus.STEP_DETECTOR
            else FreeformStepSourceStatus.STEP_COUNTER
        )
        stepCounterLastValue = null
        val listener = object : SensorEventListener {
            override fun onSensorChanged(event: SensorEvent?) {
                event ?: return
                synchronized(this@FreeformRecordingService) {
                    if (mutableState.value.status != FreeformRecordingStatus.RECORDING) return
                    val eventTimestampMillis = event.timestamp / 1_000_000L
                    if (event.sensor.type == Sensor.TYPE_STEP_COUNTER) {
                        val total = event.values.getOrNull(0) ?: return
                        val previous = stepCounterLastValue
                        val previousTimestamp = stepCounterLastEventTimestampMillis
                        stepCounterLastValue = total
                        stepCounterLastEventTimestampMillis = eventTimestampMillis
                        // A missing/negative delta is a baseline reset (reboot, sensor restart);
                        // rebaseline without inventing steps. Batching can only delay the event.
                        if (previous == null || previousTimestamp == null || total <= previous) {
                            return
                        }
                        // A counter callback can batch several steps over an unobserved span.
                        // Record the counted steps instead of one synthetic step so the tracker
                        // can bound the evidence by the delta and never assert unproven movement
                        // across the whole span.
                        val countedSteps = kotlin.math.round(total - previous).toInt()
                        movementTracker.onSteps(previousTimestamp, eventTimestampMillis, countedSteps)
                    } else {
                        // One timestamp per detected step on the same monotonic clock.
                        movementTracker.onStep(eventTimestampMillis)
                    }
                    publishLiveMovementMetricsLocked(mutableState.value.runDistanceMeters)
                }
            }

            override fun onAccuracyChanged(sensor: Sensor?, accuracy: Int) = Unit
        }
        runCatching {
            val registered = manager.registerListener(
                listener,
                sensor,
                SensorManager.SENSOR_DELAY_NORMAL,
            )
            if (registered) {
                stepListener = listener
            } else {
                movementTracker.setStepSource(FreeformStepSourceStatus.SENSOR_UNAVAILABLE)
            }
        }.onFailure { error ->
            Log.w(TAG, "Unable to start freeform step tracking", error)
            movementTracker.setStepSource(
                if (error is SecurityException) FreeformStepSourceStatus.PERMISSION_DENIED
                else FreeformStepSourceStatus.SENSOR_UNAVAILABLE
            )
        }
    }

    /** Publishes distance and confirmed movement time together so live pace stays consistent. */
    private fun publishLiveMovementMetricsLocked(distanceMeters: Double?) {
        synchronized(stateTransitionLock) {
            val state = mutableState.value
            if (state.status != FreeformRecordingStatus.RECORDING) return
            mutableState.value = state.copy(
                runDistanceMeters = distanceMeters ?: state.runDistanceMeters,
                runMovingDurationMillis = movementTracker.movingDurationMillisOrNull,
                runMovingDistanceMeters = movementTracker.supportedDistanceMetersOrNull,
            )
        }
    }

    @Synchronized
    private fun stopStepTracking() {
        stepListener?.let { listener ->
            runCatching { getSystemService<SensorManager>()?.unregisterListener(listener) }
        }
        stepListener = null
        stepCounterLastValue = null
        stepCounterLastEventTimestampMillis = null
        stepTrackingStarted = false
    }

    private fun startCyclingPower() {
        val device = cyclingPowerDeviceForSession ?: return
        val source = BleCyclingPowerSource(applicationContext, ::publishCyclingPower)
        cyclingPowerSource = source
        cyclingPowerStatusJob = serviceScope.launch {
            source.status.collect { status ->
                synchronized(stateTransitionLock) {
                    if (cyclingPowerSource === source && mutableState.value.isActive) {
                        mutableState.value = mutableState.value.copy(
                            cyclingPowerStatus = status,
                            cyclingPowerReading = if (status == CyclingPowerStatus.STREAMING)
                                mutableState.value.cyclingPowerReading else null,
                        )
                    }
                }
            }
        }
        source.connect(device.address)
    }

    private fun publishCyclingPower(reading: CyclingPowerReading) {
        synchronized(stateTransitionLock) {
            val current = mutableState.value
            if (current.status != FreeformRecordingStatus.RECORDING) return
            if (coordinator?.submitFreeformExternalSample(reading.toMotionSample()) == true) {
                mutableState.value = current.copy(cyclingPowerReading = reading,
                    cyclingPowerStatus = CyclingPowerStatus.STREAMING)
            }
        }
    }

    private fun stopCyclingPower() {
        cyclingPowerStatusJob?.cancel()
        cyclingPowerStatusJob = null
        cyclingPowerSource?.close()
        cyclingPowerSource = null
    }

    private fun stopAuxiliaryRecordingSources() {
        stopCyclingPower()
        stopGpsTracking()
    }

    @Synchronized
    private fun stopGpsTracking() {
        ++gpsGeneration
        if (gpsStartedElapsedMs != null && gpsStoppedElapsedMs == null) {
            gpsStoppedElapsedMs = SystemClock.elapsedRealtime()
        }
        stopStepTracking()
        movementTracker.finish()
        gpsListener?.let { listener ->
            runCatching { getSystemService<LocationManager>()?.removeUpdates(listener) }
        }
        gpsListener = null
    }

    @Synchronized
    private fun gpsRunSummarySnapshot(): Pair<UUID, MotionCaptureRunSummary>? {
        val sessionId = gpsSessionId ?: return null
        val start = gpsStartedElapsedMs ?: return null
        if (!gpsFixObserved) return null
        val duration = ((gpsStoppedElapsedMs ?: SystemClock.elapsedRealtime()) - start).coerceAtLeast(0L)
        movementTracker.finish()
        return sessionId to MotionCaptureRunSummary(
            totalDistanceMeters = gpsDistance.distanceMeters,
            durationMillis = duration,
            movingDurationMillis = movementTracker.movingDurationMillisOrNull,
            movementSource = movementTracker.movementSourceId,
            movingDistanceMeters = movementTracker.supportedDistanceMetersOrNull,
        )
    }

    /**
     * Re-registers the step sensor when the recording is still missing movement evidence. Start
     * registers steps itself, so this only repairs a session that began before the permission was
     * granted (or whose step source was reported unavailable) and keeps an already-working
     * detector untouched.
     */
    @Synchronized
    private fun refreshStepTrackingMeasurement() {
        if (!runningGpsForSession) return
        if (mutableState.value.status != FreeformRecordingStatus.RECORDING) return
        if (stepTrackingStarted && movementTracker.stepSource.isAvailable) return
        stopStepTracking()
        startStepTracking()
        publishLiveMovementMetricsLocked(mutableState.value.runDistanceMeters)
    }

    private fun refreshHeartRateMeasurement() {
        if (!heartRateSelectedForSession) {
            stopHeartRateMeasurement()
            return
        }
        if (mutableState.value.status != FreeformRecordingStatus.STARTING &&
            mutableState.value.status != FreeformRecordingStatus.RECORDING
        ) {
            return
        }
        // Re-assert the foreground type now that the body-sensor permission may be granted.
        startForegroundWithNotification(mutableState.value)
        stopHeartRateMeasurement()
        startHeartRateMeasurement()
    }

    private fun startForegroundWithNotification(state: FreeformRecordingState): Boolean =
        runCatching {
            val notification = FreeformRecordingNotifications.build(this, state)
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                startForeground(
                    FreeformRecordingNotifications.NOTIFICATION_ID,
                    notification,
                    foregroundServiceType()
                )
            } else {
                startForeground(FreeformRecordingNotifications.NOTIFICATION_ID, notification)
            }
            // Re-post through NotificationManager as well: Wear/Samsung notification surfaces can
            // keep showing the initial STARTING payload when the only refresh is a repeated
            // startForeground call. This guarantees the active text and Stop action are published.
            runCatching {
                FreeformRecordingNotifications.update(this, state)
            }.onFailure { exception ->
                Log.e(TAG, "Unable to refresh freeform recording notification", exception)
            }
        }.onFailure { exception ->
            Log.e(TAG, "Unable to start freeform recording foreground service", exception)
        }.isSuccess

    /**
     * Health is the precise type, but it requires a granted health permission for the selected
     * source (body sensors on older APIs, health heart-rate on API 36+). Freeform capture can still
     * record motion without heart rate, so fall back to data sync rather than losing the recording.
     * External straps use connectedDevice, which is the FGS type that matches a BLE consumer.
     */
    private fun foregroundServiceType(): Int {
        var type = ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC
        val permittedSources = availableHeartRateSourcesForSession.filter { source ->
            FreeformHeartRatePermissions.hasPermissions(applicationContext, setOf(source))
        }
        if (permittedSources.any { !it.isExternalDevice }) {
            type = type or ServiceInfo.FOREGROUND_SERVICE_TYPE_HEALTH
        }
        if (permittedSources.any { it.isExternalDevice } ||
            (cyclingPowerDeviceForSession != null &&
                BleCyclingPowerSource.missingPermissions(applicationContext).isEmpty())) {
            type = type or ServiceInfo.FOREGROUND_SERVICE_TYPE_CONNECTED_DEVICE
        }
        if (runningGpsForSession &&
            ContextCompat.checkSelfPermission(this, Manifest.permission.ACCESS_FINE_LOCATION) ==
            PackageManager.PERMISSION_GRANTED
        ) {
            type = type or ServiceInfo.FOREGROUND_SERVICE_TYPE_LOCATION
        }
        return type
    }

    private fun FreeformCaptureFailure?.toRecordingFailure(): FreeformRecordingFailure = when (this) {
        FreeformCaptureFailure.NO_SENSORS_SELECTED -> FreeformRecordingFailure.NO_SENSORS_SELECTED
        FreeformCaptureFailure.SENSORS_UNAVAILABLE -> FreeformRecordingFailure.SENSORS_UNAVAILABLE
        FreeformCaptureFailure.LOW_STORAGE -> FreeformRecordingFailure.LOW_STORAGE
        FreeformCaptureFailure.START_FAILED, null -> FreeformRecordingFailure.START_FAILED
    }

    companion object {
        private const val TAG = "FreeformRecordingService"
        private const val START_TIMEOUT_MS = 10_000L
        private const val START_JOIN_TIMEOUT_MS = 12_000L
        private const val START_CLEANUP_TIMEOUT_MS = 5_000L
        private const val HEART_RATE_RETRY_MS = 5_000L
        private const val HEART_RATE_ONLY_SESSION_START_TIMEOUT_MS = 3_000L
        private const val HEART_RATE_SESSION_POLL_MS = 50L
        private const val HEART_RATE_INITIAL_RETRY_MAX_DELAY_MS = 30_000L

        /**
         * Guards every freeform state transition. The state is process-wide, so start and stop
         * must atomically decide who owns the terminal transition instead of checking a status
         * and writing it in a later step.
         */
        private val stateTransitionLock = Any()

        /**
         * Process-wide calorie session, because live selection and recording state are
         * process-wide. One service instance owns a recording, but a companion selection must be
         * reflected in the same tracker immediately rather than at the next sample.
         */
        private val calorieTracker = FreeformCalorieTracker()

        /** Invalidates a profile read that outlives the start attempt which requested it. */
        private var calorieProfileGenerationForSession = 0L

        const val ACTION_START = "com.gabstra.myworkoutassistant.FREEFORM_RECORD_START"
        const val ACTION_STOP = "com.gabstra.myworkoutassistant.FREEFORM_RECORD_STOP"
        const val ACTION_DISCARD = "com.gabstra.myworkoutassistant.FREEFORM_RECORD_DISCARD"
        const val ACTION_REFRESH_HEART_RATE =
            "com.gabstra.myworkoutassistant.FREEFORM_RECORD_REFRESH_HEART_RATE"
        const val ACTION_REFRESH_STEPS =
            "com.gabstra.myworkoutassistant.FREEFORM_RECORD_REFRESH_STEPS"
        private const val DISCARD_TIMEOUT_MS = 30_000L

        private val mutableState = MutableStateFlow(FreeformRecordingState())
        val state = mutableState.asStateFlow()

        private val mutableHeartRateBpm = MutableStateFlow<Int?>(null)
        val heartRateBpm = mutableHeartRateBpm.asStateFlow()

        private val mutableHeartRateBpmBySource =
            MutableStateFlow<Map<FreeformHeartRateSource, Int>>(emptyMap())
        val heartRateBpmBySource = mutableHeartRateBpmBySource.asStateFlow()

        private val mutableLiveHeartRateSource =
            MutableStateFlow<FreeformHeartRateSource?>(null)
        val liveHeartRateSource = mutableLiveHeartRateSource.asStateFlow()

        private var discardCompletion: CompletableDeferred<Boolean>? = null

        fun start(context: Context) {
            val available = FreeformHeartRateSourceCatalog.availableSources(context)
            val enabled = if (
                MotionSensorType.HEART_RATE in FreeformSensorPreferences.enabledSensors(context)
            ) {
                FreeformSensorPreferences.enabledHeartRateSources(context)
            } else {
                emptySet()
            }
            val activeSource = chooseActiveHeartRateSource(
                enabled = enabled,
                available = enabled intersect available,
                preferred = FreeformSensorPreferences.liveHeartRateSource(context, enabled),
            )
            synchronized(stateTransitionLock) {
                if (state.value.isActive) return
                mutableLiveHeartRateSource.value = activeSource
                mutableState.value = FreeformRecordingState(
                    status = FreeformRecordingStatus.STARTING,
                    heartRateSelected = enabled.isNotEmpty(),
                    heartRateSource = activeSource,
                    heartRateSources = enabled,
                )
            }
            val intent = Intent(context, FreeformRecordingService::class.java)
                .setAction(ACTION_START)
            runCatching {
                ContextCompat.startForegroundService(context, intent)
            }.onFailure { exception ->
                Log.e(TAG, "Unable to start freeform recording service", exception)
                synchronized(stateTransitionLock) {
                    if (mutableState.value.status == FreeformRecordingStatus.STARTING) {
                        mutableState.value = FreeformRecordingState(
                            status = FreeformRecordingStatus.FAILED,
                            failure = FreeformRecordingFailure.START_FAILED,
                        )
                    }
                }
            }
        }

        fun stop(context: Context) {
            // The service re-checks this under the transition lock; rejecting here avoids even
            // delivering a stop intent while preparation is still running.
            if (!state.value.canStopRecording) return
            context.startService(
                Intent(context, FreeformRecordingService::class.java).setAction(ACTION_STOP)
            )
        }

        /** Starts an explicit discard (fire-and-forget). Prefer [discardAndAwait] for navigation. */
        fun discard(context: Context) {
            if (!state.value.isActive) return
            context.startService(
                Intent(context, FreeformRecordingService::class.java).setAction(ACTION_DISCARD)
            )
        }

        /**
         * Interrupts and deletes the current recording, returning true only after the service has
         * stopped all collectors and removed this session's rows/files. Never saves or syncs.
         */
        suspend fun discardAndAwait(context: Context): Boolean {
            if (!state.value.isActive) return true
            val completion = CompletableDeferred<Boolean>()
            synchronized(stateTransitionLock) {
                discardCompletion?.cancel()
                discardCompletion = completion
            }
            context.startService(
                Intent(context, FreeformRecordingService::class.java).setAction(ACTION_DISCARD)
            )
            return withTimeoutOrNull(DISCARD_TIMEOUT_MS) { completion.await() } ?: false
        }

        private fun completeDiscard(success: Boolean) {
            val completion = synchronized(stateTransitionLock) {
                discardCompletion.also { discardCompletion = null }
            }
            completion?.complete(success)
        }

        /** Retries heart-rate measurement after the user grants the body-sensor permission. */
        fun refreshHeartRate(context: Context) {
            if (state.value.status != FreeformRecordingStatus.STARTING &&
                state.value.status != FreeformRecordingStatus.RECORDING
            ) {
                return
            }
            context.startService(
                Intent(context, FreeformRecordingService::class.java)
                    .setAction(ACTION_REFRESH_HEART_RATE)
            )
        }

        /**
         * Retries step tracking after the user grants ACTIVITY_RECOGNITION mid-recording. Without
         * this a session that started denied keeps reporting an unavailable moving pace for its
         * whole duration even though the step sensor became readable.
         */
        fun refreshMovementTracking(context: Context) {
            if (state.value.status != FreeformRecordingStatus.STARTING &&
                state.value.status != FreeformRecordingStatus.RECORDING
            ) {
                return
            }
            context.startService(
                Intent(context, FreeformRecordingService::class.java)
                    .setAction(ACTION_REFRESH_STEPS)
            )
        }

        fun isOpenRecordingIntent(intent: Intent?): Boolean =
            intent?.action == OPEN_FREEFORM_RECORDING_ACTION

        /**
         * True only when the selected source can actually provide heart rate. An explicitly
         * selected strap whose config disappeared is reported as unavailable by the service
         * rather than silently replaced by the watch sensor.
         */
        fun isHeartRateAvailable(context: Context, workoutStore: com.gabstra.myworkoutassistant.shared.WorkoutStore): Boolean {
            val availableSources = FreeformHeartRateSourceCatalog.availableSources(
                context, FreeformExternalHeartRateSources.configured(workoutStore),
            )
            return FreeformSensorPreferences.enabledHeartRateSources(context)
                .any { it in availableSources }
        }

        /** Enabled heart-rate sources for the next session, including currently unavailable ones. */
        fun enabledHeartRateSources(context: Context): Set<FreeformHeartRateSource> =
            FreeformSensorPreferences.enabledHeartRateSources(context)

        /** Union of permissions needed by every enabled heart-rate source. */
        fun requiredHeartRatePermissions(context: Context): List<String> =
            FreeformHeartRatePermissions.requiredPermissions(
                context,
                FreeformSensorPreferences.enabledHeartRateSources(context)
            )

        fun missingHeartRatePermissions(context: Context): List<String> =
            FreeformHeartRatePermissions.missingPermissions(
                context,
                FreeformSensorPreferences.enabledHeartRateSources(context),
            )

        /**
         * Optional permission needed only to read the step detector/counter used as movement
         * evidence. It is requested alongside the mandatory start permissions but never gates
         * the recording: a denial leaves moving pace unavailable while GPS distance still works.
         */
        fun missingOptionalMovementPermission(context: Context): String? {
            if (!FreeformSensorPreferences.isRunningGpsEnabled(context)) return null
            if (Build.VERSION.SDK_INT < Build.VERSION_CODES.Q) return null
            val sensorManager = context.getSystemService(Context.SENSOR_SERVICE) as? SensorManager
                ?: return null
            val hasStepSignal = sensorManager.getDefaultSensor(Sensor.TYPE_STEP_DETECTOR) != null ||
                sensorManager.getDefaultSensor(Sensor.TYPE_STEP_COUNTER) != null
            if (!hasStepSignal) return null
            return Manifest.permission.ACTIVITY_RECOGNITION.takeIf {
                ContextCompat.checkSelfPermission(context, it) != PackageManager.PERMISSION_GRANTED
            }
        }

        /**
         * Everything a freeform start must request: notifications plus the permissions for the
         * selected collectors. A power-only or motion-only session must not require permission
         * to read heart rate. Every selected source contributes its own requirements, so
         * a start can never launch a collector whose permission was denied. Home/recording screens
         * should request exactly this list before [start].
         */
        fun missingFreeformStartPermissions(context: Context): List<String> {
            val heartRateEnabled =
                MotionSensorType.HEART_RATE in FreeformSensorPreferences.enabledSensors(context)
            return (
                missingWorkoutPermissions(
                    context = context,
                    heartRateSource = HeartRateSource.WATCH_SENSOR,
                ).filter { it == Manifest.permission.POST_NOTIFICATIONS } +
                (if (heartRateEnabled) missingHeartRatePermissions(context) else emptyList()) +
                (if (CyclingPowerPreferences.enabled(context))
                    BleCyclingPowerSource.missingPermissions(context) else emptyList()) +
                (if (FreeformSensorPreferences.isRunningGpsEnabled(context) &&
                    ContextCompat.checkSelfPermission(context, Manifest.permission.ACCESS_FINE_LOCATION) !=
                    PackageManager.PERMISSION_GRANTED
                ) listOf(Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.ACCESS_COARSE_LOCATION)
                else emptyList())
                ).distinct()
        }

        /**
         * The full set a freeform start should *request*: the mandatory start permissions plus the
         * optional movement permission. Only [missingFreeformStartPermissions] gates the start, so
         * denying ACTIVITY_RECOGNITION still records with an unavailable moving pace while a grant
         * turns step-based pace on. Home and recording entry points must request this list and
         * validate against the mandatory list.
         */
        fun missingFreeformStartPermissionRequest(context: Context): List<String> =
            (missingFreeformStartPermissions(context) +
                listOfNotNull(missingOptionalMovementPermission(context))).distinct()

        /**
         * Cycles the single live indicator through the session's enabled sources, mirroring the
         * exercise controls-page tap behavior. Streams remain recorded independently.
         */
        fun cycleLiveHeartRateSource(context: Context): FreeformHeartRateSource? {
            val current = state.value
            val candidates = current.heartRateSources.toList()
            if (candidates.size <= 1) return mutableLiveHeartRateSource.value
            val active = mutableLiveHeartRateSource.value
            val nextIndex = ((candidates.indexOf(active).takeIf { it >= 0 } ?: -1) + 1) %
                candidates.size
            val next = candidates[nextIndex]
            return if (selectLiveHeartRateSource(context, next)) {
                next
            } else {
                mutableLiveHeartRateSource.value
            }
        }

        /** Selects which enabled source feeds the single live BPM indicator for this session. */
        fun selectLiveHeartRateSource(
            context: Context,
            source: FreeformHeartRateSource,
        ): Boolean {
            if (source !in state.value.heartRateSources) return false
            FreeformSensorPreferences.setHeartRateSource(context, source)
            synchronized(stateTransitionLock) {
                // Publish the label, status and BPM in one state snapshot. Updating only the live
                // source/BPM flows leaves the screen naming the previous stream until that stream's
                // next sample refreshes the state.
                val selectedState = mutableState.value.withSelectedLiveHeartRateSource(
                    source = source,
                    bpmBySource = mutableHeartRateBpmBySource.value,
                )
                if (selectedState == null) {
                    // The selection lost a race with a stop/restart that removed the source.
                    return false
                }
                // A source switch ends the previous integration run immediately, including its
                // displayed rate, before a late old-source sample can arrive.
                calorieTracker.onSelectionChanged(
                    source = source,
                    isStreaming = selectedState.isCalorieSourceStreaming(),
                )
                mutableLiveHeartRateSource.value = source
                mutableState.value = selectedState.copy(
                    caloriesKcal = calorieTracker.caloriesKcal,
                    caloriesPerMinute = calorieTracker.caloriesPerMinute,
                )
                // Other sources keep their own readings in heartRateBpmBySource; only the single
                // live indicator value changes.
                mutableHeartRateBpm.value = mutableHeartRateBpmBySource.value[source]
                return true
            }
        }

        /** Surfaces a startup-recovered session on the recording page without a live service. */
        fun reportRecoveredSession(startedAtEpochMs: Long) {
            synchronized(stateTransitionLock) {
                if (state.value.isActive) return
                mutableState.value = FreeformRecordingState(
                    status = FreeformRecordingStatus.SAVED,
                    lastSavedStartedAtEpochMs = startedAtEpochMs,
                )
            }
        }
    }
}

/**
 * Atomically-checkable transition owned by the start attempt. Returns null when a stop already
 * moved the state off STARTING so the stop path owns the session and must finalize it.
 */
internal fun FreeformRecordingState.startingToRecording(
    startedAtEpochMs: Long?,
    nowEpochMs: Long,
): FreeformRecordingState? =
    if (status == FreeformRecordingStatus.STARTING) {
        copy(
            status = FreeformRecordingStatus.RECORDING,
            // A live notification must always carry a start time for its elapsed timer.
            startedAtEpochMs = startedAtEpochMs ?: this.startedAtEpochMs ?: nowEpochMs,
        )
    } else {
        null
    }

/**
 * Atomically-checkable stop transition. A retry of a failed stop is allowed; any other inactive
 * state has nothing to stop. The session start is carried forward so a stop during STARTING can
 * still show the saved start time.
 */
internal fun FreeformRecordingState.toStopping(
    knownStartedAtEpochMs: Long?,
): FreeformRecordingState? {
    val canRetryStop = status == FreeformRecordingStatus.FAILED &&
        failure == FreeformRecordingFailure.STOP_FAILED
    if (!isActive && !canRetryStop) return null
    return copy(
        status = FreeformRecordingStatus.STOPPING,
        startedAtEpochMs = knownStartedAtEpochMs ?: startedAtEpochMs,
        failure = null,
    )
}

/**
 * Converts wall-clock epochs to the elapsed-realtime base used by [MotionSensorSample]. Standard
 * sensor readings arrive with no timestamp, so they use the callback clock directly; Samsung
 * readings carry epoch milliseconds and are anchored to the clock captured when collection started.
 */
internal data class HeartRateTimeBase(
    val epochAtAnchorMs: Long,
    val elapsedAtAnchorNanos: Long,
) {
    fun elapsedNanosFor(epochMs: Long): Long =
        (elapsedAtAnchorNanos + (epochMs - epochAtAnchorMs) * 1_000_000L).coerceAtLeast(0L)
}

/**
 * Maps the service's single heart-rate collector into the capture stream. The service stays the
 * sole collector, so the standard sensor is never registered a second time and Samsung Health
 * readings use exactly the same persistence path.
 */
internal object FreeformHeartRateSampleMapper {
    const val MIN_USABLE_BPM = 25
    const val MAX_USABLE_BPM = 250

    fun isUsableReading(sample: MeasureMessageSensor.MeasureData): Boolean =
        HeartRateQuality.isUsable(sample.heartRateStatus) &&
            sample.bpm in MIN_USABLE_BPM..MAX_USABLE_BPM

    /**
     * Returns null for readings that must not be persisted: unusable sensor quality, implausible
     * BPM, or a duplicate/out-of-order clock. [previousElapsedNanos] suppresses reconnect replays.
     */
    fun toSample(
        sample: MeasureMessageSensor.MeasureData,
        source: FreeformHeartRateSource,
        timeBase: HeartRateTimeBase,
        arrivalEpochMs: Long,
        arrivalElapsedNanos: Long,
        previousElapsedNanos: Long?,
    ): MotionSensorSample? {
        if (!isUsableReading(sample)) return null
        val hasSourceTimestamp = sample.timestampMs > 0
        val epochTimeMs = if (hasSourceTimestamp) sample.timestampMs else arrivalEpochMs
        val elapsedRealtimeNanos = if (hasSourceTimestamp) {
            timeBase.elapsedNanosFor(epochTimeMs)
        } else {
            arrivalElapsedNanos
        }
        if (previousElapsedNanos != null && elapsedRealtimeNanos <= previousElapsedNanos) {
            return null
        }
        return MotionSensorSample(
            sensorType = MotionSensorType.HEART_RATE,
            epochTimeMs = epochTimeMs,
            elapsedRealtimeNanos = elapsedRealtimeNanos,
            accuracy = sample.heartRateStatus ?: 0,
            x = sample.bpm.toFloat(),
            y = 0f,
            z = 0f,
            source = source.toMotionSampleSource(),
        )
    }
}

/**
 * Maps strap notifications into the capture stream. External straps deliver an arrival clock but
 * no source timestamp, so the callback time is the sample time and the stored schema stays the
 * same as the watch/Samsung paths.
 */
internal object FreeformExternalHeartRateSampleMapper {
    fun isUsableReading(bpm: Int): Boolean =
        bpm in FreeformHeartRateSampleMapper.MIN_USABLE_BPM..
            FreeformHeartRateSampleMapper.MAX_USABLE_BPM

    fun toSample(
        sample: ExternalHrSample,
        source: FreeformHeartRateSource,
        arrivalEpochMs: Long,
        arrivalElapsedNanos: Long,
        previousElapsedNanos: Long?,
    ): MotionSensorSample? {
        if (!isUsableReading(sample.bpm)) return null
        if (previousElapsedNanos != null && arrivalElapsedNanos <= previousElapsedNanos) {
            return null
        }
        return MotionSensorSample(
            sensorType = MotionSensorType.HEART_RATE,
            epochTimeMs = arrivalEpochMs,
            elapsedRealtimeNanos = arrivalElapsedNanos,
            accuracy = 0,
            x = sample.bpm.toFloat(),
            y = 0f,
            z = 0f,
            source = source.toMotionSampleSource(),
        )
    }
}

/** Maps the freeform collector enum onto the persisted sample provenance enum. */
internal fun FreeformHeartRateSource.toMotionSampleSource(): MotionSampleSource = when (this) {
    FreeformHeartRateSource.WATCH_SENSOR -> MotionSampleSource.WATCH_SENSOR
    FreeformHeartRateSource.SAMSUNG_HEALTH -> MotionSampleSource.SAMSUNG_HEALTH
    FreeformHeartRateSource.POLAR_BLE -> MotionSampleSource.POLAR_BLE
    FreeformHeartRateSource.WHOOP_BLE -> MotionSampleSource.WHOOP_BLE
}

/**
 * A reading buffered during preparation was captured before the session existed. Persisting its
 * original epoch would make it predate the session start, so it is clamped to the real start while
 * keeping a monotonic elapsed clock.
 */
internal fun clampWarmUpSampleToSessionStart(
    sample: MotionSensorSample,
    sessionStartEpochMs: Long,
    nowElapsedNanos: Long,
): MotionSensorSample =
    if (sample.epochTimeMs < sessionStartEpochMs) {
        sample.copy(
            epochTimeMs = sessionStartEpochMs,
            elapsedRealtimeNanos = maxOf(nowElapsedNanos, sample.elapsedRealtimeNanos),
        )
    } else {
        sample
    }
