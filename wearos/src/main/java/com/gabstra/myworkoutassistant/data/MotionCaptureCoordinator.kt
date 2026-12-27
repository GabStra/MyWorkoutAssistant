package com.gabstra.myworkoutassistant.data

import com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerPreferences
import android.content.Context
import android.os.Build
import android.os.SystemClock
import android.util.Log
import com.gabstra.myworkoutassistant.shared.AppDatabase
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureChunkCompressor
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureChunkFormat
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureDetailLevel
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureSensorConfig
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureExerciseCandidate
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureEventRecord
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureEventType
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureExportService
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureJson
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureLabel
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureLabelKind
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureLabelMapper
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureReviewStatus
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureSampleRate
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureRunSummary
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureSegmentDao
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureSegmentEntity
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureSegmentRecord
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureSessionDao
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureSessionEditor
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureSessionEntity
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureSessionRecord
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureSessionStatus
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureWorkoutCatalog
import com.gabstra.myworkoutassistant.shared.motion.MotionSampleSource
import com.gabstra.myworkoutassistant.shared.motion.MotionSensorSample
import com.gabstra.myworkoutassistant.shared.motion.MotionSensorType
import com.gabstra.myworkoutassistant.shared.workout.ui.WorkoutScreenState
import com.gabstra.myworkoutassistant.shared.workout.ui.WorkoutSessionPhase
import com.gabstra.myworkoutassistant.shared.Workout
import com.gabstra.myworkoutassistant.shared.setdata.BodyWeightSetData
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutState
import com.gabstra.myworkoutassistant.reps.RepDetector
import com.gabstra.myworkoutassistant.reps.ShadowConfirmation
import com.gabstra.myworkoutassistant.reps.ShadowJournal
import com.gabstra.myworkoutassistant.reps.ShadowWindow
import com.gabstra.myworkoutassistant.shared.profile.Profiles
import com.gabstra.myworkoutassistant.shared.setdata.SetData
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import java.time.ZoneId
import com.gabstra.myworkoutassistant.reps.StillnessTracker
import com.gabstra.myworkoutassistant.repository.MotionRegistration
import com.gabstra.myworkoutassistant.repository.MotionSensorRepository
import com.gabstra.myworkoutassistant.sync.SensorSessionSyncWorker
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Deferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.async
import kotlinx.coroutines.cancelAndJoin
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import java.io.File
import java.io.FileInputStream
import java.io.IOException
import java.time.LocalDateTime
import java.util.zip.GZIPInputStream
import java.util.UUID

data class MotionCaptureReviewSession(
    val session: MotionCaptureSessionRecord,
    val segments: List<MotionCaptureSegmentRecord>,
    val sessionDirectory: File
)

/**
 * Process-wide claim on the sensor stream. The workout capture coordinator and the freeform
 * recording service own separate [MotionCaptureCoordinator] instances, so an in-memory claim is
 * needed for them to see each other: a session keeps the claim while it is ACTIVE, including
 * while a workout is paused, and only the session that holds it may start sensor collection.
 */
internal object MotionCaptureCaptureOwnership {
    private var ownerSessionId: UUID? = null

    @Synchronized
    fun owner(): UUID? = ownerSessionId

    /** Returns true when [sessionId] may capture; a different live owner blocks the claim. */
    @Synchronized
    fun tryClaim(sessionId: UUID): Boolean {
        val owner = ownerSessionId
        if (owner != null && owner != sessionId) return false
        ownerSessionId = sessionId
        return true
    }

    @Synchronized
    fun release(sessionId: UUID) {
        if (ownerSessionId == sessionId) ownerSessionId = null
    }
}

/**
 * Picks the session a discard must delete when a concurrent stop already cleared the active
 * session. The observed id is authoritative; the coordinator's just-finalized id is only a
 * fallback for the narrow window where the service read the id after the stop reset it.
 */
internal fun resolveDiscardTargetSessionId(
    observedSessionId: UUID?,
    lastFinalizedFreeformSessionId: UUID?,
): UUID? = observedSessionId ?: lastFinalizedFreeformSessionId

/** Why a user-requested freeform capture could not start. */
enum class FreeformCaptureFailure {
    /** The persisted selection is empty, so there is nothing to record. */
    NO_SENSORS_SELECTED,
    /** The selection contains no available motion sensor the capture stream can use. */
    SENSORS_UNAVAILABLE,
    LOW_STORAGE,
    START_FAILED
}

/**
 * Resolved freeform sensor selection for one recording. [enabledSensors] is the user's selection
 * restricted to hardware this watch exposes (heart rate included); [captureSensors] is the motion
 * subset written to the capture stream. Heart rate is owned by [FreeformRecordingService], so it
 * is deliberately absent from [captureSensors] to avoid registering the same sensor twice.
 */
internal data class FreeformCaptureSensorPlan(
    val enabledSensors: Set<MotionSensorType> = emptySet(),
    val captureSensors: Set<MotionSensorType> = emptySet(),
    val heartRateEnabled: Boolean = false,
    val cyclingPowerEnabled: Boolean = false,
    val failure: FreeformCaptureFailure? = null,
)

/** Motion sensors the freeform capture stream can actually persist (heart rate excluded). */
private val FREEFORM_CAPTURE_SENSOR_TYPES: Set<MotionSensorType> =
    FreeformSensorPreferences.SELECTABLE_SENSORS.toSet() -
        MotionSensorType.HEART_RATE

/**
 * Maximum time a sample may wait in memory before it is checkpointed to a chunk file. The
 * count-based threshold alone assumes a high-rate stream; heart rate-only recordings deliver about
 * one sample per second, so waiting for 500 samples would leave roughly eight minutes unflushed.
 * Thirty seconds bounds process-death loss without creating excessive small files.
 */
internal const val CHUNK_CHECKPOINT_INTERVAL_MS = 30_000L

internal fun isDifferentMotionCaptureSession(
    oldWorkoutId: UUID?, oldStart: LocalDateTime?, newWorkoutId: UUID?, newStart: LocalDateTime?,
): Boolean = oldWorkoutId != newWorkoutId ||
    (oldStart != null && newStart != null && oldStart != newStart)

internal fun resolveWorkoutMotionCapture(
    isSessionOverride: Boolean,
    enabledOverride: Boolean?,
    rateOverride: MotionCaptureSampleRate?,
    profileRate: MotionCaptureSampleRate,
    workoutEnabled: Boolean = true,
    workoutRate: MotionCaptureSampleRate? = null,
): Pair<Boolean, MotionCaptureSampleRate> =
    (if (isSessionOverride) enabledOverride ?: workoutEnabled else workoutEnabled) to
        (if (isSessionOverride) rateOverride ?: workoutRate ?: profileRate else workoutRate ?: profileRate)

/**
 * Buffer for the chunk being written. A flush snapshots the buffer, writes the snapshot, and only
 * then [commit]s it, so a failed or interrupted write leaves the samples available for the next
 * flush. Samples appended while the snapshot is being written remain buffered for the next chunk.
 */
internal class PendingSampleBuffer {
    private val samples = mutableListOf<MotionSensorSample>()
    private var firstElapsedRealtimeNanos: Long? = null
    private var latestElapsedRealtimeNanos: Long = Long.MIN_VALUE

    val size: Int get() = samples.size

    fun isEmpty(): Boolean = samples.isEmpty()

    fun snapshot(): List<MotionSensorSample> = samples.toList()

    fun add(sample: MotionSensorSample) {
        if (samples.isEmpty()) {
            firstElapsedRealtimeNanos = sample.elapsedRealtimeNanos
        }
        samples.add(sample)
        if (sample.elapsedRealtimeNanos > latestElapsedRealtimeNanos) {
            latestElapsedRealtimeNanos = sample.elapsedRealtimeNanos
        }
    }

    /**
     * Removes exactly the samples owned by [snapshot]. Returns false without touching the buffer
     * when the snapshot no longer matches its prefix, so a stale flush can never erase new data.
     */
    fun commit(snapshot: List<MotionSensorSample>): Boolean {
        if (snapshot.isEmpty() || samples.size < snapshot.size) return false
        if (samples.subList(0, snapshot.size) != snapshot) return false
        samples.subList(0, snapshot.size).clear()
        refreshTimeBounds()
        return true
    }

    fun clear() {
        samples.clear()
        firstElapsedRealtimeNanos = null
        latestElapsedRealtimeNanos = Long.MIN_VALUE
    }

    /** True when the count threshold or the elapsed-time checkpoint requires a flush. */
    fun shouldCheckpoint(
        chunkSampleCount: Int,
        maxDurationMs: Long = CHUNK_CHECKPOINT_INTERVAL_MS,
    ): Boolean {
        if (samples.isEmpty()) return false
        if (samples.size >= chunkSampleCount) return true
        val first = firstElapsedRealtimeNanos ?: return false
        return latestElapsedRealtimeNanos - first >= maxDurationMs * 1_000_000L
    }

    private fun refreshTimeBounds() {
        firstElapsedRealtimeNanos = samples.firstOrNull()?.elapsedRealtimeNanos
        latestElapsedRealtimeNanos =
            samples.maxOfOrNull { it.elapsedRealtimeNanos } ?: Long.MIN_VALUE
    }
}

/**
 * Chunk files that hold sample data, excluding event files and in-flight `.tmp` writes.
 * Legacy v1 `.csv` chunks are included so recovery still recognizes recordings written before the
 * binary format; [gzipSessionChunks] already compresses them with the same filter.
 */
internal fun isChunkDataFile(fileName: String): Boolean =
    fileName.startsWith("chunk_") &&
        (
            fileName.endsWith(".csv") ||
                fileName.endsWith(".csv.gz") ||
            fileName.endsWith(MotionCaptureChunkFormat.FILE_EXTENSION) ||
                fileName.endsWith("${MotionCaptureChunkFormat.FILE_EXTENSION}.gz")
            )

/**
 * An interrupted freeform session with no persisted chunk is not a recording. Promoting it to
 * COMPLETED would sync an empty session; the normal stop path stores the same state as ABANDONED.
 */
internal fun interruptedFreeformRecoveryStatus(
    hasPersistedChunks: Boolean,
): MotionCaptureSessionStatus =
    if (hasPersistedChunks) {
        MotionCaptureSessionStatus.COMPLETED
    } else {
        MotionCaptureSessionStatus.ABANDONED
    }

/**
 * Pure selection validation shared by the coordinator and unit tests. A heart-rate-only selection
 * is valid when heart rate is available: the recording service feeds its collector into the same
 * capture stream, so it can produce chunks without a motion sensor.
 */
internal fun planFreeformCaptureSensors(
    selectedSensors: Set<MotionSensorType>,
    availableSensors: Set<MotionSensorType>,
): FreeformCaptureSensorPlan {
    if (selectedSensors.isEmpty()) {
        return FreeformCaptureSensorPlan(failure = FreeformCaptureFailure.NO_SENSORS_SELECTED)
    }
    val enabled = selectedSensors intersect availableSensors intersect
        (FREEFORM_CAPTURE_SENSOR_TYPES + MotionSensorType.HEART_RATE + MotionSensorType.CYCLING_POWER)
    val captureSensors = enabled - MotionSensorType.HEART_RATE - MotionSensorType.CYCLING_POWER
    val heartRateEnabled = MotionSensorType.HEART_RATE in enabled
    val cyclingPowerEnabled = MotionSensorType.CYCLING_POWER in enabled
    if (captureSensors.isEmpty() && !heartRateEnabled && !cyclingPowerEnabled) {
        return FreeformCaptureSensorPlan(
            enabledSensors = enabled,
            heartRateEnabled = false,
            failure = FreeformCaptureFailure.SENSORS_UNAVAILABLE,
        )
    }
    return FreeformCaptureSensorPlan(
        enabledSensors = enabled,
        captureSensors = captureSensors,
        heartRateEnabled = heartRateEnabled,
        cyclingPowerEnabled = cyclingPowerEnabled,
    )
}

/**
 * Entry-point helper: whether the current selection can produce a freeform recording on this
 * watch. It intentionally does not require the core workout sensors because every individual
 * motion sensor is selectable.
 */
fun hasRecordableFreeformSensors(
    selectedSensors: Set<MotionSensorType>,
    availableSensors: Set<MotionSensorType>,
): Boolean = planFreeformCaptureSensors(selectedSensors, availableSensors).failure == null

data class MotionCaptureUiState(
    val collectionEnabled: Boolean = false,
    val detailLevel: MotionCaptureDetailLevel = MotionCaptureDetailLevel.FULL,
    val sampleRate: MotionCaptureSampleRate = MotionCaptureSampleRate.HZ_50,
    val hasRequiredSensors: Boolean = false,
    val isCapturing: Boolean = false,
    /** True while a freeform (no workout) capture session is active. */
    val isFreeformCapture: Boolean = false,
    /** Wall-clock start of the active freeform session, for the ongoing recording page. */
    val freeformStartedAtEpochMs: Long? = null,
    /** Last failed freeform start attempt; cleared by the next start. */
    val freeformStartFailure: FreeformCaptureFailure? = null,
    val activeSessionId: UUID? = null,
    val latestReviewSession: MotionCaptureReviewSession? = null,
    val lastExportDirectory: String? = null
)

/**
 * Cheap snapshot of everything the motion-capture label depends on. Two ticks with the same key
 * produce the same [MotionCaptureLabelMapper] result.
 */
private data class MotionCaptureLabelKey(
    val workoutId: UUID,
    val workoutStateType: Class<out WorkoutState>,
    val exerciseId: UUID?,
    val setId: UUID?,
    val setIndex: UInt?,
    val isWarmupSet: Boolean,
    val isCalibrationSet: Boolean,
    val isAutoRegulationSet: Boolean,
    val isIntraSetRest: Boolean
)

/**
 * Everything that can change the outcome of [MotionCaptureCoordinator.onScreenStateChanged]'s
 * launched work. Timer progress callbacks rebuild the screen state every tick; when this key is
 * unchanged the launch is redundant.
 */
private data class MotionCaptureTickKey(
    val labelKey: MotionCaptureLabelKey,
    val sessionPhase: WorkoutSessionPhase,
    val collectionEnabled: Boolean,
    val detailLevel: MotionCaptureDetailLevel,
    val sampleRate: MotionCaptureSampleRate,
    val hasRequiredSensors: Boolean,
    val workoutHistoryId: UUID?,
    val activeSessionId: UUID?,
    val activeSessionWorkoutId: UUID?,
    val activeSessionWorkoutHistoryId: UUID?,
    val isCaptureJobActive: Boolean
)

class MotionCaptureCoordinator(
    private val context: Context,
    private val appDatabase: AppDatabase,
    private val sensorRepository: MotionSensorRepository,
    private val scope: CoroutineScope,
    private val activeWorkoutHistoryIdProvider: () -> UUID?,
    private val appVersionProvider: () -> String,
    private val profileSampleRateProvider: () -> MotionCaptureSampleRate = { MotionCaptureSampleRate.HZ_50 },
    private val onStillnessChanged: (Boolean) -> Unit = {}
) {
    private val sessionDao: MotionCaptureSessionDao = appDatabase.motionCaptureSessionDao()
    private val segmentDao: MotionCaptureSegmentDao = appDatabase.motionCaptureSegmentDao()
    private val exportService = MotionCaptureExportService()
    private var sensorConfig =
        MotionCaptureDetailLevel.FULL.toSensorConfig(MotionCaptureSampleRate.HZ_50)

    init {
        sensorRepository.logInventory()
    }

    private val _uiState = MutableStateFlow(
        MotionCaptureUiState(
            // Motion capture is on by default; the workout settings toggle overrides it per session.
            collectionEnabled = true,
            hasRequiredSensors = sensorRepository.hasCoreSensors()
        )
    )
    val uiState: StateFlow<MotionCaptureUiState> = _uiState.asStateFlow()

    private var activeSession: MotionCaptureSessionRecord? = null
    private var activeSegment: MotionCaptureSegmentRecord? = null
    private var activeLabel: MotionCaptureLabel? = null
    private var lastObservedWorkoutState: com.gabstra.myworkoutassistant.shared.workout.state.WorkoutState? = null
    private var segmentSequenceIndex = 0
    private var captureJob: Job? = null
    private val collectionMutex = Mutex()
    private var registration: MotionRegistration? = null
    private var inbox: MotionSampleInbox? = null
    /** Serializes stop paths: the service can request a stop while a start job is also tearing down. */
    private val stopMutex = Mutex()
    /**
     * Terminal finalization must outlive the owning service/activity scope. A fire-and-forget stop
     * launched on [scope] could be cancelled before its NonCancellable body starts.
     */
    private val finalizationScope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    @Volatile private var shadow: ShadowSession? = null

    private inner class ShadowSession(val session: MotionCaptureSessionRecord, profile: File) {
        val window = ShadowWindow()
        val confirmations = Channel<ShadowConfirmation>(Channel.UNLIMITED)
        val worker = finalizationScope.launch {
            val journal = ShadowJournal(profile, sessionsRootDirectory().resolve(session.sessionDirectoryName))
            for (input in confirmations) {
                try {
                    collectionMutex.withLock {
                        if (shadow === this@ShadowSession) flushSensorQueue()
                    }
                    journal.record(input, window.snapshot(input.start, input.end))
                } catch (error: Exception) {
                    Log.w(TAG, "Could not record shadow comparison", error)
                }
            }
        }
    }

    internal fun recordShadowConfirmation(state: WorkoutState.Set, exercise: Exercise, historical: SetData?) {
        val current = shadow ?: return
        if (state.skipped || state.isWarmupSet || state.isCalibrationSet) return
        val confirmed = repCount(state.currentSetData)?.takeIf { it > 0 } ?: return
        val segment = activeSegment?.takeIf {
            it.sessionId == current.session.id && it.autoLabel.setId == state.set.id
        }
        val start = state.startTime?.atZone(ZoneId.systemDefault())?.toInstant()?.toEpochMilli()
            ?: segment?.startedAtEpochMs ?: return
        val notes = listOfNotNull(exercise.placementNotes, exercise.notes).joinToString(" ")
        val perSide = state.intraSetTotal == null &&
            Regex("\\b(per side|each side|per lato)\\b", RegexOption.IGNORE_CASE).containsMatchIn(notes)
        current.confirmations.trySend(ShadowConfirmation(
            activeWorkoutHistoryIdProvider() ?: current.session.id, state.exerciseId,
            exercise.exerciseDefinitionId ?: exercise.recurringExerciseId ?: state.exerciseId,
            state.set.id, state.setIndex, state.intraSetCounter, start, System.currentTimeMillis(),
            perSide, repCount(historical), confirmed
        ))
    }
    /** Samples buffered for the in-progress chunk; serialized to a binary chunk file on flush. */
    private val pendingChunkSamples = PendingSampleBuffer()
    /** Serializes snapshots, chunk writes and commits so one flush cannot drop another's samples. */
    private val chunkFlushMutex = Mutex()
    private var currentChunkIndex = 0
    private var journal: MotionChunkJournal? = null
    private var publishing: Deferred<MotionCaptureSegmentRecord>? = null
    private var lowStorageAbortTriggered = false
    private var captureToggledOnManually = false
    /** Per-workout override; null means "use the preference". Scoped by workout id. */
    private var sessionOverrideEnabled: Boolean? = null
    /** Per-workout detail override; null means [MotionCaptureDetailLevel.FULL]. */
    private var sessionOverrideDetailLevel: MotionCaptureDetailLevel? = null
    /** Per-workout sample-rate override; null uses the profile default. */
    private var sessionOverrideSampleRate: MotionCaptureSampleRate? = null
    private var overrideWorkoutId: UUID? = null
    private var overrideWorkoutStartTime: LocalDateTime? = null
    private var currentWorkoutId: UUID? = null
    private var lastScreenState: WorkoutScreenState? = null
    private var repDetector: RepDetector? = null
    private var repDetectorSensor: MotionSensorType? = null
    /**
     * External samples (freeform heart rate) are accepted from the recording service and merged
     * into the capture coroutine. The channel is the service's only path into the capture stream,
     * so the capture stream keeps one writer and no second hardware registration is needed.
     */
    @Volatile
    private var externalSampleChannel: MotionSampleInbox? = null
    /** Number of samples written to the active session; used to reject an empty "saved" session. */
    @Volatile
    private var recordedSampleCount = 0
    /** Samples consumed by the capture writer, including ones still buffered in memory. */
    @Volatile
    private var writtenSampleCount = 0
    private val observedHeartRateSources = linkedSetOf<String>()
    /** Set before cancelling a start so its cleanup discards instead of finalizing a save. */
    @Volatile
    private var discardRequested = false
    /**
     * Serializes the discard intent with the stop path's "may I enqueue sync?" decision. Without
     * this, a stop that checked the flag just before [requestDiscard] could still schedule a sync
     * for a recording the user just discarded.
     */
    private val discardSyncLock = Any()
    private val stillnessTracker = StillnessTracker()
    private var lastStillness = true
    private val eventsFileName = "events.csv"
    private var lastProcessedTickKey: MotionCaptureTickKey? = null
    private var lastProcessedWorkout: Workout? = null
    private var cachedLabelKey: MotionCaptureLabelKey? = null
    private var cachedLabelWorkout: Workout? = null
    private var cachedLabel: MotionCaptureLabel? = null
    private var cachedCandidatesWorkout: Workout? = null
    private var cachedCandidates: List<MotionCaptureExerciseCandidate> = emptyList()

    companion object {
        private const val TAG = "MotionCapture"
        private const val MIN_FREE_BYTES_FOR_CAPTURE = 200L * 1024 * 1024
        /**
         * Freeform session finalized by the most recent stop. Process-wide because a concurrent
         * stop can stopSelf while the discard intent is still being delivered, which creates a
         * fresh service/coordinator instance that must still delete exactly that session.
         */
        @Volatile
        private var lastFinalizedFreeformSessionId: UUID? = null
    }

    private fun sessionsRootDirectory(): File =
        File(context.filesDir, "motion_capture/sessions").apply { mkdirs() }

    /** Deletes only [sessionDirectoryName] directly below the capture root; never a sibling. */
    private fun deleteSessionDirectory(sessionDirectoryName: String): Boolean {
        val root = sessionsRootDirectory().canonicalFile
        val target = File(root, sessionDirectoryName).canonicalFile
        if (target.parentFile != root) {
            Log.e(TAG, "Refusing to delete session directory outside capture root: $target")
            return false
        }
        return !target.exists() || target.deleteRecursively()
    }

    private fun exportsRootDirectory(): File =
        File(context.filesDir, "motion_capture/exports").apply { mkdirs() }

    /**
     * Hardware this watch can actually capture from. Heart rate may come from the standard sensor,
     * or a configured Polar/WHOOP strap; the same catalog drives the settings
     * chooser and the recording service so a heart-rate-only session resolves consistently.
     */
    private fun freeformAvailableSensors(): Set<MotionSensorType> {
        val motionSensors = sensorRepository.availableSensors() +
            if (CyclingPowerPreferences.device(context) != null) setOf(MotionSensorType.CYCLING_POWER)
            else emptySet()
        val heartRateAvailable =
            FreeformHeartRateSourceCatalog.availableSources(context).isNotEmpty()
        return if (heartRateAvailable) {
            motionSensors + MotionSensorType.HEART_RATE
        } else {
            motionSensors
        }
    }

    private fun labelKeyFor(workoutState: WorkoutState, workout: Workout): MotionCaptureLabelKey =
        when (workoutState) {
            is WorkoutState.Set -> MotionCaptureLabelKey(
                workoutId = workout.id,
                workoutStateType = workoutState.javaClass,
                exerciseId = workoutState.exerciseId,
                setId = workoutState.set.id,
                setIndex = workoutState.setIndex,
                isWarmupSet = workoutState.isWarmupSet,
                isCalibrationSet = workoutState.isCalibrationSet,
                isAutoRegulationSet = workoutState.isAutoRegulationWorkSet,
                isIntraSetRest = false
            )
            is WorkoutState.Rest -> MotionCaptureLabelKey(
                workoutId = workout.id,
                workoutStateType = workoutState.javaClass,
                exerciseId = workoutState.exerciseId,
                setId = workoutState.set.id,
                setIndex = null,
                isWarmupSet = false,
                isCalibrationSet = false,
                isAutoRegulationSet = false,
                isIntraSetRest = workoutState.isIntraSetRest
            )
            else -> MotionCaptureLabelKey(
                workoutId = workout.id,
                workoutStateType = workoutState.javaClass,
                exerciseId = null,
                setId = null,
                setIndex = null,
                isWarmupSet = false,
                isCalibrationSet = false,
                isAutoRegulationSet = false,
                isIntraSetRest = false
            )
        }

    private fun tickKeyFor(screenState: WorkoutScreenState): MotionCaptureTickKey {
        val uiState = _uiState.value
        val session = activeSession
        return MotionCaptureTickKey(
            labelKey = labelKeyFor(screenState.workoutState, screenState.selectedWorkout),
            sessionPhase = screenState.sessionPhase,
            collectionEnabled = uiState.collectionEnabled,
            detailLevel = uiState.detailLevel,
            sampleRate = uiState.sampleRate,
            hasRequiredSensors = uiState.hasRequiredSensors,
            workoutHistoryId = activeWorkoutHistoryIdProvider(),
            activeSessionId = session?.id,
            activeSessionWorkoutId = session?.workoutId,
            activeSessionWorkoutHistoryId = session?.workoutHistoryId,
            isCaptureJobActive = captureJob?.isActive == true
        )
    }

    /** Deterministic per workout object; rebuilt only when the workout instance changes. */
    private fun candidatesFor(workout: Workout): List<MotionCaptureExerciseCandidate> {
        if (cachedCandidatesWorkout === workout) {
            return cachedCandidates
        }
        return MotionCaptureWorkoutCatalog.buildCandidates(workout).also {
            cachedCandidatesWorkout = workout
            cachedCandidates = it
        }
    }

    /** Reuses the mapper result while the label inputs and workout instance are unchanged. */
    private fun resolveLabel(
        screenState: WorkoutScreenState,
        labelKey: MotionCaptureLabelKey
    ): MotionCaptureLabel? {
        if (cachedLabelKey == labelKey && cachedLabelWorkout === screenState.selectedWorkout) {
            return cachedLabel
        }
        return MotionCaptureLabelMapper.map(
            screenState.workoutState,
            screenState.selectedWorkout
        ).also {
            cachedLabelKey = labelKey
            cachedLabelWorkout = screenState.selectedWorkout
            cachedLabel = it
        }
    }

    /**
     * Per-workout override of the motion-capture default. Not persisted: the next workout
     * starts from the preference again.
     */
    fun setSessionCollectionEnabled(enabled: Boolean) {
        prepareSessionOverride()
        sessionOverrideEnabled = enabled
        captureToggledOnManually = enabled
        _uiState.value = _uiState.value.copy(collectionEnabled = enabled)
        // The toggle may be flipped back before another screen-state tick is processed, so force
        // the next onScreenStateChanged call to run capture/label work.
        lastProcessedTickKey = null
        if (!enabled) {
            scope.launch {
                if (activeSession != null) stopCapture(MotionCaptureSessionStatus.ABANDONED)
            }
        } else {
            // Turning it back on mid-workout starts recording immediately.
            lastScreenState?.let { onScreenStateChanged(it) }
        }
    }

    /**
     * Per-workout detail level, mirroring [setSessionCollectionEnabled]: resets to FULL for the
     * next workout. A switch mid-session restarts sensor collection with the new config.
     */
    fun setSessionDetailLevel(level: MotionCaptureDetailLevel) {
        if (_uiState.value.detailLevel == level) return
        prepareSessionOverride()
        sessionOverrideDetailLevel = level
        applyDetailLevel(level)
        restartForSensorConfigChange()
    }

    private fun workoutConfig(level: MotionCaptureDetailLevel, rate: MotionCaptureSampleRate): MotionCaptureSensorConfig {
        val config = level.toSensorConfig(rate)
        if (level != MotionCaptureDetailLevel.LIGHTWEIGHT ||
            MotionSensorType.LINEAR_ACCELERATION in sensorRepository.availableSensors()
        ) return config
        // Keep the live detector usable on watches without a linear acceleration sensor.
        return config.copy(enabledSensors = config.enabledSensors.map {
            if (it == MotionSensorType.LINEAR_ACCELERATION) MotionSensorType.ACCELEROMETER else it
        })
    }

    private fun applyDetailLevel(level: MotionCaptureDetailLevel) {
        if (_uiState.value.detailLevel == level) return
        sensorConfig = workoutConfig(level, _uiState.value.sampleRate)
        _uiState.value = _uiState.value.copy(detailLevel = level)
    }

    /**
     * Per-workout sample rate, resetting to the profile default for the next workout.
     * A switch mid-session restarts sensor collection with the new config.
     */
    fun setSessionSampleRate(rate: MotionCaptureSampleRate) {
        if (_uiState.value.sampleRate == rate) return
        prepareSessionOverride()
        sessionOverrideSampleRate = rate
        applySampleRate(rate)
        restartForSensorConfigChange()
    }

    private fun restartForSensorConfigChange() {
        lastProcessedTickKey = null
        scope.launch {
            stopMutex.withLock {
                collectionMutex.withLock {
                    endCollection()
                    updateActiveSessionSensorConfig()
                }
            }
            lastProcessedTickKey = null
            lastScreenState?.let { onScreenStateChanged(it) }
        }
    }

    private fun applySampleRate(rate: MotionCaptureSampleRate) {
        if (_uiState.value.sampleRate == rate) return
        sensorConfig = workoutConfig(_uiState.value.detailLevel, rate)
        _uiState.value = _uiState.value.copy(sampleRate = rate)
    }

    private fun prepareSessionOverride() {
        val start = lastScreenState?.startWorkoutTime
        if (isDifferentMotionCaptureSession(overrideWorkoutId, overrideWorkoutStartTime, currentWorkoutId, start)) {
            sessionOverrideEnabled = null
            sessionOverrideDetailLevel = null
            sessionOverrideSampleRate = null
            overrideWorkoutStartTime = start
        }
        overrideWorkoutId = currentWorkoutId
        if (start != null) overrideWorkoutStartTime = start
    }

    /** Keeps the self-describing session record in sync with a mid-session level switch. */
    private suspend fun updateActiveSessionSensorConfig() {
        val session = activeSession ?: return
        val updatedConfig = sensorConfig.copy(
            observedSensors = sensorRepository.observedSensors(sensorConfig).sorted().toList(),
            userInitiated = session.sensorConfig.userInitiated
        )
        if (updatedConfig == session.sensorConfig) return
        val updated = session.copy(sensorConfig = updatedConfig)
        sessionDao.insert(updated.toEntity())
        activeSession = updated
    }

    fun onScreenStateChanged(screenState: WorkoutScreenState) {
        lastScreenState = screenState
        currentWorkoutId = screenState.selectedWorkout.id
        val start = screenState.startWorkoutTime
        if (overrideWorkoutId == currentWorkoutId && start != null) {
            if (overrideWorkoutStartTime == null) {
                overrideWorkoutStartTime = start
            } else if (isDifferentMotionCaptureSession(overrideWorkoutId, overrideWorkoutStartTime, currentWorkoutId, start)) {
                overrideWorkoutId = null
                overrideWorkoutStartTime = null
                sessionOverrideEnabled = null
                sessionOverrideDetailLevel = null
                sessionOverrideSampleRate = null
            }
        }
        val (enabled, sampleRate) = resolveWorkoutMotionCapture(
            isSessionOverride = overrideWorkoutId == currentWorkoutId,
            enabledOverride = sessionOverrideEnabled,
            rateOverride = sessionOverrideSampleRate,
            profileRate = activeSession?.sensorConfig?.sampleRateHz
                ?.let { hz -> MotionCaptureSampleRate.entries.firstOrNull { it.hz == hz } }
                ?: profileSampleRateProvider(),
            workoutEnabled = screenState.selectedWorkout.motionCaptureEnabled,
            workoutRate = if (activeSession != null) null else screenState.selectedWorkout.motionCaptureSampleRate,
        )
        val detailLevel = if (overrideWorkoutId == currentWorkoutId) {
            sessionOverrideDetailLevel ?: MotionCaptureDetailLevel.FULL
        } else {
            MotionCaptureDetailLevel.FULL
        }
        applyDetailLevel(detailLevel)
        applySampleRate(sampleRate)
        if (_uiState.value.collectionEnabled != enabled) {
            _uiState.value = _uiState.value.copy(collectionEnabled = enabled)
        }
        val tickKey = tickKeyFor(screenState)
        if (tickKey == lastProcessedTickKey && lastProcessedWorkout === screenState.selectedWorkout) {
            // Keep the previous-state snapshot fresh for exit-event rep counts without doing
            // capture or label work on redundant timer ticks.
            if (lastObservedWorkoutState !== screenState.workoutState) {
                lastObservedWorkoutState = screenState.workoutState
            }
            return
        }
        lastProcessedTickKey = tickKey
        lastProcessedWorkout = screenState.selectedWorkout
        if (!enabled || !_uiState.value.hasRequiredSensors) {
            if (activeSession != null) {
                scope.launch { stopCapture(effectiveStopStatus(MotionCaptureSessionStatus.ABANDONED)) }
            }
            return
        }

        val shouldCapture = screenState.sessionPhase == WorkoutSessionPhase.ACTIVE &&
            screenState.workoutState !is com.gabstra.myworkoutassistant.shared.workout.state.WorkoutState.Completed
        if (!shouldCapture) {
            if (activeSession != null) {
                scope.launch { stopCapture(MotionCaptureSessionStatus.COMPLETED) }
            }
            return
        }

        scope.launch {
            val captureSettled = startCaptureIfNeeded(screenState.selectedWorkout)
            stopMutex.withLock {
                collectionMutex.withLock collection@{
                    val session = activeSession ?: return@collection
                    val label = resolveLabel(screenState, tickKey.labelKey)
                    if (captureJob?.isActive != true) {
                        startSensorCollection(session, label?.kind)
                    } else if (label != activeLabel) {
                        registration?.flush()
                        withContext(Dispatchers.Main.immediate) {
                            registration?.setActiveSet(label?.kind == MotionCaptureLabelKind.EXERCISE)
                            inbox?.setWorkoutPhase(label?.kind, registration?.detectorType)
                        }
                    }
                    val queue = checkNotNull(inbox)
                    queue.afterSamples(checkNotNull(captureJob)) { syncLabel(screenState, label) }
                }
            }
            if (!captureSettled) {
                // Low storage: retry on the next tick so capture starts once space is available.
                lastProcessedTickKey = null
            }
        }
    }

    suspend fun onPaused() {
        collectionMutex.withLock {
            endCollection()
            activeSession?.let { flushPendingChunk(it) }
            _uiState.value = _uiState.value.copy(isCapturing = false)
        }
    }

    suspend fun onWorkoutExited() {
        stopCapture(effectiveStopStatus(MotionCaptureSessionStatus.ABANDONED))
    }

    /** A freeform session is a deliberate recording: never discard it, only complete it. */
    private fun effectiveStopStatus(status: MotionCaptureSessionStatus): MotionCaptureSessionStatus =
        if (status == MotionCaptureSessionStatus.ABANDONED && activeSession?.sensorConfig?.freeform == true) {
            MotionCaptureSessionStatus.COMPLETED
        } else {
            status
        }

    /**
     * Starts a freeform capture session with no workout attached: one open TRANSITION segment
     * spans the whole recording, and exercise labeling happens offline during review/analysis.
     */
    fun startFreeformCapture(selectedSensors: Set<MotionSensorType>? = null): Job {
        // Clear synchronously so the recording service cannot observe a failure from the
        // previous attempt while this start is still being scheduled.
        _uiState.value = _uiState.value.copy(freeformStartFailure = null)
        synchronized(discardSyncLock) {
            discardRequested = false
        }
        return scope.launch {
            if (activeSession != null) return@launch
            // Only a new, idle coordinator may reset the recording counters and ingestion channel.
            recordedSampleCount = 0
            externalSampleChannel?.close()
            externalSampleChannel = null
            val selection = selectedSensors ?: FreeformSensorPreferences.enabledSensors(context)
            val availableSensors = freeformAvailableSensors()
            val plan = planFreeformCaptureSensors(selection, availableSensors)
            if (plan.failure != null) {
                Log.e(
                    TAG,
                    "Freeform capture not started - ${plan.failure} " +
                        "(selected=$selection available=$availableSensors)"
                )
                _uiState.value = _uiState.value.copy(
                    freeformStartFailure = plan.failure
                )
                return@launch
            }
            val baseConfig = MotionCaptureSensorConfig()
            val resolvedConfig =
                FreeformSensorPreferences.applySelection(baseConfig, plan.enabledSensors).let {
                    if (plan.cyclingPowerEnabled)
                        it.copy(enabledSensors = it.enabledSensors + MotionSensorType.CYCLING_POWER)
                    else it
                }
            // Heart rate is collected once, by the recording service. Keeping it out of the
            // motion capture stream avoids a second registration of the same sensor.
            val captureConfig = resolvedConfig.copy(
                enabledSensors = resolvedConfig.enabledSensors.filter {
                    it != MotionSensorType.HEART_RATE && it != MotionSensorType.CYCLING_POWER
                }
            )
            if (captureConfig.enabledSensors.isEmpty() && !plan.heartRateEnabled && !plan.cyclingPowerEnabled) {
                Log.e(TAG, "Freeform capture not started - no capturable motion sensors")
                _uiState.value = _uiState.value.copy(
                    freeformStartFailure = FreeformCaptureFailure.SENSORS_UNAVAILABLE
                )
                return@launch
            }
            val usableSpace = withContext(Dispatchers.IO) { sessionsRootDirectory().usableSpace }
            if (usableSpace < MIN_FREE_BYTES_FOR_CAPTURE) {
                Log.e(TAG, "Freeform capture not started - low storage (free=$usableSpace bytes)")
                _uiState.value = _uiState.value.copy(
                    freeformStartFailure = FreeformCaptureFailure.LOW_STORAGE
                )
                return@launch
            }
            val sessionId = UUID.randomUUID()
            if (!MotionCaptureCaptureOwnership.tryClaim(sessionId)) {
                // A workout (possibly paused) still owns the sensors through its ACTIVE session.
                Log.e(TAG, "Freeform capture not started - sensors owned by ${MotionCaptureCaptureOwnership.owner()}")
                _uiState.value = _uiState.value.copy(
                    freeformStartFailure = FreeformCaptureFailure.START_FAILED
                )
                return@launch
            }
            try {
                // The capture stream uses the selected motion sensors only; the persisted
                // config keeps the full selection (including heart rate) so review/analysis can
                // tell what the user asked to record.
                sensorConfig = captureConfig
                val session = MotionCaptureSessionRecord(
                    id = sessionId,
                    workoutId = UUID.randomUUID(),
                    workoutHistoryId = null,
                    status = MotionCaptureSessionStatus.ACTIVE,
                    startedAtEpochMs = System.currentTimeMillis(),
                    endedAtEpochMs = null,
                    deviceManufacturer = Build.MANUFACTURER,
                    deviceModel = Build.MODEL,
                    deviceName = Build.DEVICE,
                    appVersion = appVersionProvider(),
                    sessionDirectoryName = sessionId.toString(),
                    sensorConfig = resolvedConfig.copy(
                        // The motion capture stream contains the selected motion sensors only;
                        // heart rate is delivered separately by the recording service.
                        observedSensors = sensorRepository.observedSensors(captureConfig)
                            .sorted().toList(),
                        // The watch review panel was rejected by design; freeform labeling lives
                        // offline (PC review tool / phone Sensor Sessions).
                        userInitiated = false,
                        freeform = true
                    ),
                    exerciseCandidates = emptyList()
                )
                sessionDao.insert(session.toEntity())
                activeSession = session
                lastFinalizedFreeformSessionId = null
                activeLabel = null
                lastObservedWorkoutState = null
                activeSegment = null
                segmentSequenceIndex = 0
                resetChunkState()
                // Heart rate samples arrive from the recording service through this channel. It
                // is created only for a freeform session whose plan includes heart rate, so the
                // service remains the single collector and the capture coroutine the single writer.
                externalSampleChannel = if (plan.heartRateEnabled || plan.cyclingPowerEnabled) {
                    MotionSampleInbox(::writeSamples)
                } else {
                    null
                }
                captureToggledOnManually = false
                withContext(Dispatchers.IO) {
                    val sessionDirectory = sessionsRootDirectory().resolve(session.sessionDirectoryName).apply { mkdirs() }
                    initializeEventsFile(sessionDirectory)
                }
                // One segment for the whole recording; flushPendingChunk attaches every chunk to it.
                val startedAtEpochMs = System.currentTimeMillis()
                val startedAtElapsedRealtimeNanos = SystemClock.elapsedRealtimeNanos()
                val segment = MotionCaptureSessionEditor.startSegment(
                    sessionId = sessionId,
                    sequenceIndex = segmentSequenceIndex++,
                    label = MotionCaptureLabel(
                        kind = MotionCaptureLabelKind.TRANSITION,
                        stateName = "Freeform",
                        noRepExpected = true
                    ),
                    startedAtEpochMs = startedAtEpochMs,
                    startedAtElapsedRealtimeNanos = startedAtElapsedRealtimeNanos
                )
                segmentDao.insert(segment.toEntity())
                activeSegment = segment
                activeLabel = segment.autoLabel
                collectionMutex.withLock { startSensorCollection(session, phase = null) }
                _uiState.value = _uiState.value.copy(
                    isFreeformCapture = true,
                    freeformStartedAtEpochMs = session.startedAtEpochMs,
                    freeformStartFailure = null
                )
            } catch (cancellation: CancellationException) {
                // Cancellation means the owning service is going away or an explicit discard
                // cancelled this start. Keep the partial session recoverable, but delete it when
                // the discard intent already won.
                withContext(NonCancellable) {
                    if (discardRequested) {
                        runCatching {
                            discardFreeformCaptureAndAwaitFinalization(sessionId)
                        }
                    } else {
                        runCatching { stopCapture(MotionCaptureSessionStatus.COMPLETED) }
                        MotionCaptureCaptureOwnership.release(sessionId)
                    }
                }
                throw cancellation
            } catch (exception: Exception) {
                Log.e(TAG, "Freeform capture failed to start", exception)
                _uiState.value = _uiState.value.copy(
                    freeformStartFailure = FreeformCaptureFailure.START_FAILED
                )
                if (discardRequested) {
                    // The user explicitly discarded while this start was still creating files.
                    runCatching {
                        discardFreeformCaptureAndAwaitFinalization(sessionId)
                    }
                } else {
                    // A partially created session stays recoverable instead of being deleted.
                    runCatching { stopCapture(MotionCaptureSessionStatus.COMPLETED) }
                    MotionCaptureCaptureOwnership.release(sessionId)
                }
            }
        }
    }

    /** Stops the active freeform session as COMPLETED and schedules its sync to the phone. */
    fun stopFreeformCapture(
        runSummary: MotionCaptureRunSummary? = null,
        runSummarySessionId: UUID? = null,
        caloriesKcal: Int? = null,
        caloriesSessionId: UUID? = null,
        stopwatchRecordsMillis: List<Long> = emptyList(),
    ) {
        // Terminal persistence must finish even when the owning activity/service is going away.
        finalizationScope.launch(NonCancellable) {
            if (runSummary != null && runSummarySessionId != null) {
                val saved = runCatching {
                    checkpointFreeformRunSummary(
                        runSummary.totalDistanceMeters,
                        runSummary.durationMillis,
                        runSummarySessionId,
                        runSummary.movingDurationMillis,
                        runSummary.movementSource,
                        runSummary.movingDistanceMeters,
                    )
                }.onFailure { Log.e(TAG, "Unable to save final freeform run summary", it) }
                    .getOrDefault(false)
                if (!saved) return@launch
            }
            if (caloriesKcal != null && caloriesSessionId != null) {
                val saved = runCatching { checkpointFreeformCalories(caloriesKcal, caloriesSessionId) }
                    .onFailure { Log.e(TAG, "Unable to save freeform calorie estimate", it) }
                    .getOrDefault(false)
                if (!saved) return@launch
            }
            if (stopwatchRecordsMillis.isNotEmpty() && caloriesSessionId != null) {
                val saved = runCatching {
                    checkpointFreeformStopwatch(stopwatchRecordsMillis, caloriesSessionId)
                }.onFailure { Log.e(TAG, "Unable to save freeform stopwatch records", it) }
                    .getOrDefault(false)
                if (!saved) return@launch
            }
            stopFreeformCaptureAndAwaitFinalization()
        }
    }

    /**
     * Stops the freeform session and returns only after chunk compression and segment-reference
     * reconciliation have completed (or failed). Callers may publish SAVED afterwards.
     */
    suspend fun stopFreeformCaptureAndAwaitFinalization(): Boolean {
        // stopCapture is serialized by stopMutex, so a concurrent fire-and-forget stop is joined
        // here even when activeSession was already cleared: the mutex is released only after its
        // finalization finished.
        return try {
            stopCapture(MotionCaptureSessionStatus.COMPLETED)
            // A session with no samples is stored as ABANDONED and is not synced; enqueue only a
            // real recording. Sync must still be scheduled when compression failed because the
            // uncompressed chunks remain syncable.
            if (recordedSampleCount > 0) {
                enqueueFreeformSyncIfNotDiscarded()
            }
            true
        } catch (exception: kotlinx.coroutines.CancellationException) {
            throw exception
        } catch (exception: Exception) {
            // Keep the session ACTIVE and the service in STOP_FAILED so the stop can retry.
            Log.e(TAG, "Freeform capture failed to stop cleanly", exception)
            enqueueFreeformSyncIfNotDiscarded()
            false
        }
    }

    /**
     * Enqueues the phone sync unless an explicit discard already owns this session. The check and
     * the enqueue share [discardSyncLock] with [requestDiscard], so a concurrent discard can never
     * observe a "not discarded" decision and then be followed by a sync.
     */
    fun enqueueFreeformSyncIfNotDiscarded(): Boolean = synchronized(discardSyncLock) {
        if (discardRequested) return@synchronized false
        SensorSessionSyncWorker.enqueue(context)
        true
    }

    /**
     * Accepts one usable heart-rate reading from the recording service. Returns false when there is
     * no freeform capture channel, so a late sample can never resurrect a stopped session.
     */
    fun submitFreeformHeartRateSample(sample: MotionSensorSample): Boolean {
        if (sample.sensorType != MotionSensorType.HEART_RATE) return false
        return submitFreeformExternalSample(sample)
    }

    fun submitFreeformExternalSample(sample: MotionSensorSample): Boolean {
        if (sample.sensorType !in setOf(MotionSensorType.HEART_RATE, MotionSensorType.CYCLING_POWER)) return false
        if (activeSession?.sensorConfig?.enabledSensors?.contains(sample.sensorType) != true) return false
        val channel = externalSampleChannel ?: return false
        return channel.offer(sample)
    }

    /** Number of samples persisted for the most recent freeform session. */
    fun freeformRecordedSampleCount(): Int = recordedSampleCount

    /**
     * Number of samples consumed by the capture writer, including samples still held in the
     * pending chunk. Readiness must use this instead of [freeformRecordedSampleCount], which only
     * advances when a chunk is flushed (up to 30 s later for a heart-rate-only stream).
     */
    fun freeformWrittenSampleCount(): Int = writtenSampleCount

    /**
     * Stops every collector/writer for the current freeform session and deletes only that
     * session's database rows and directory. No chunk is compressed, completed, queued or synced.
     * The whole operation is serialized with capture start/stop and is non-cancellable.
     *
     * [sessionId] is the id the caller observed for the session. It is used only when a stop won
     * the serialization race and already cleared [activeSession]: the row is still deleted, but
     * only after confirming it is the same freeform session, so no other recording is touched.
     */
    suspend fun discardFreeformCaptureAndAwaitFinalization(sessionId: UUID? = null): Boolean =
        withContext(NonCancellable) {
            synchronized(discardSyncLock) { discardRequested = true }
            stopMutex.withLock {
                val currentSession = activeSession
                if (currentSession != null && currentSession.sensorConfig.freeform != true) {
                    // The service only owns freeform capture; never tear down a workout session.
                    Log.w(TAG, "Refusing to discard non-freeform session ${currentSession.id}")
                    return@withLock false
                }
                try {
                    collectionMutex.withLock { endCollection(discard = true) }
                    stillnessTracker.reset()
                    notifyStillness(true)
                    externalSampleChannel = null
                    pendingChunkSamples.clear()
                    publishing?.cancelAndJoin()
                    publishing = null
                    journal = null
                    val session = activeSession
                    var discardedCleanly = true
                    if (session != null) {
                        if (session.sensorConfig.freeform == true) {
                            sessionDao.deleteById(session.id)
                            segmentDao.deleteBySessionId(session.id)
                            MotionCaptureCaptureOwnership.release(session.id)
                            deleteSessionDirectory(session.sessionDirectoryName)
                        } else {
                            // Never delete a workout-owned session from the freeform discard path.
                            Log.w(TAG, "Refusing to discard non-freeform session ${session.id}")
                            discardedCleanly = false
                        }
                    } else if (sessionId != null) {
                        // A concurrent stop may have finalized and cleared the active session
                        // before this discard acquired the mutex. Delete the exact session the
                        // caller observed, never an arbitrary latest row.
                        discardedCleanly = discardStoppedSession(sessionId)
                    } else {
                        // The stop cleared activeSessionId before the service could observe it.
                        // Fall back to the session this coordinator just finalized.
                        resolveDiscardTargetSessionId(
                            observedSessionId = null,
                            lastFinalizedFreeformSessionId = lastFinalizedFreeformSessionId,
                        )?.let { finalizedSessionId ->
                            discardedCleanly = discardStoppedSession(finalizedSessionId)
                        }
                    }
                    activeSession = null
                    activeSegment = null
                    activeLabel = null
                    lastObservedWorkoutState = null
                    segmentSequenceIndex = 0
                    recordedSampleCount = 0
                    writtenSampleCount = 0
                    observedHeartRateSources.clear()
                    lowStorageAbortTriggered = false
                    if (discardedCleanly) lastFinalizedFreeformSessionId = null
                    _uiState.value = _uiState.value.copy(
                        isCapturing = false,
                        isFreeformCapture = false,
                        freeformStartedAtEpochMs = null,
                        freeformStartFailure = null,
                        activeSessionId = null,
                    )
                    discardedCleanly
                } catch (exception: Exception) {
                    Log.e(TAG, "Freeform discard failed", exception)
                    false
                }
            }
        }

    /**
     * Marks an explicit discard intent before waiting for the stop mutex. A stop that is already
     * finalizing then skips its sync enqueue, and the discard deletes the session afterwards.
     */
    fun requestDiscard() {
        synchronized(discardSyncLock) { discardRequested = true }
    }

    /** Deletes a freeform session that a racing stop already finalized; no-op when unsafe. */
    private suspend fun discardStoppedSession(sessionId: UUID): Boolean {
        val entity = sessionDao.getById(sessionId) ?: return true
        val config = MotionCaptureJson.sensorConfigFromJson(entity.sensorConfigJson)
        if (config.freeform != true) {
            Log.w(TAG, "Refusing to discard non-freeform session $sessionId")
            return false
        }
        sessionDao.deleteById(entity.id)
        segmentDao.deleteBySessionId(entity.id)
        MotionCaptureCaptureOwnership.release(entity.id)
        deleteSessionDirectory(entity.sessionDirectoryName)
        return true
    }

    /** Fire-and-forget discard for service destruction, where no suspending caller remains. */
    fun discardFreeformCapture() {
        finalizationScope.launch(NonCancellable) {
            discardFreeformCaptureAndAwaitFinalization()
        }
    }

    suspend fun confirmSegment(segmentId: UUID) {
        val segment = segmentDao.getById(segmentId)?.toRecord() ?: return
        val updated = MotionCaptureSessionEditor.confirmSegment(segment)
        segmentDao.insert(updated.toEntity())
        recordReviewChangedEvent(updated, "confirmed")
        refreshLatestReview()
    }

    suspend fun markSegmentRest(segmentId: UUID) {
        val segment = segmentDao.getById(segmentId)?.toRecord() ?: return
        val restLabel = segment.correctedLabel ?: segment.autoLabel.copy(
            kind = MotionCaptureLabelKind.REST
        )
        val updated = MotionCaptureSessionEditor.relabelSegment(
            segment = segment,
            correctedLabel = restLabel,
            reviewStatus = MotionCaptureReviewStatus.MARKED_REST
        )
        segmentDao.insert(updated.toEntity())
        recordReviewChangedEvent(updated, "marked_rest")
        refreshLatestReview()
    }

    suspend fun relabelSegment(
        segmentId: UUID,
        candidate: MotionCaptureExerciseCandidate
    ) {
        val segment = segmentDao.getById(segmentId)?.toRecord() ?: return
        val correctedLabel = segment.autoLabel.copy(
            kind = MotionCaptureLabelKind.EXERCISE,
            exerciseId = candidate.exerciseId,
            exerciseName = candidate.exerciseName,
            exerciseType = candidate.exerciseType,
            supersetId = candidate.supersetId,
            noRepExpected = candidate.noRepExpected
        )
        val updated = MotionCaptureSessionEditor.relabelSegment(
            segment = segment,
            correctedLabel = correctedLabel,
            reviewStatus = MotionCaptureReviewStatus.RELABELED
        )
        segmentDao.insert(updated.toEntity())
        recordReviewChangedEvent(updated, "relabeled")
        refreshLatestReview()
    }

    suspend fun dropSegment(segmentId: UUID) {
        val segment = segmentDao.getById(segmentId)?.toRecord() ?: return
        val updated = MotionCaptureSessionEditor.relabelSegment(
            segment = segment,
            correctedLabel = segment.correctedLabel ?: segment.autoLabel,
            reviewStatus = MotionCaptureReviewStatus.DROPPED
        )
        segmentDao.insert(updated.toEntity())
        recordReviewChangedEvent(updated, "dropped")
        refreshLatestReview()
    }

    suspend fun exportLatestReviewSession(): String? {
        val reviewSession = _uiState.value.latestReviewSession ?: return null
        val exportDirectory = withContext(Dispatchers.IO) {
            exportService.export(
                session = reviewSession.session,
                segments = reviewSession.segments.filter { it.reviewStatus != MotionCaptureReviewStatus.DROPPED },
                sessionDirectory = reviewSession.sessionDirectory,
                exportRootDirectory = exportsRootDirectory()
            )
        }
        _uiState.value = _uiState.value.copy(lastExportDirectory = exportDirectory.absolutePath)
        return exportDirectory.absolutePath
    }

    private suspend fun startCaptureIfNeeded(workout: Workout): Boolean {
        val usableSpace = withContext(Dispatchers.IO) { sessionsRootDirectory().usableSpace }
        if (usableSpace < MIN_FREE_BYTES_FOR_CAPTURE) {
            Log.e(TAG, "Motion capture not started - low storage (free=$usableSpace bytes)")
            return false
        }
        val historyId = activeWorkoutHistoryIdProvider()
        val currentSession = activeSession
        if (currentSession != null && currentSession.workoutId == workout.id) {
            if (currentSession.workoutHistoryId == historyId || historyId == null) {
                return true
            }
            if (currentSession.workoutHistoryId == null) {
                val updatedSession = currentSession.copy(workoutHistoryId = historyId)
                sessionDao.insert(updatedSession.toEntity())
                activeSession = updatedSession
                return true
            }
        }
        if (currentSession != null) {
            stopCapture(effectiveStopStatus(MotionCaptureSessionStatus.ABANDONED))
        }
        val sessionId = UUID.randomUUID()
        if (!MotionCaptureCaptureOwnership.tryClaim(sessionId)) {
            // The freeform service holds the sensors; the next screen-state tick retries.
            Log.w(TAG, "Workout capture not started - sensors owned by ${MotionCaptureCaptureOwnership.owner()}")
            return false
        }
        val sessionDirectoryName = sessionId.toString()
        val candidates = candidatesFor(workout)
        val session = MotionCaptureSessionRecord(
            id = sessionId,
            workoutId = workout.id,
            workoutHistoryId = historyId,
            status = MotionCaptureSessionStatus.ACTIVE,
            startedAtEpochMs = System.currentTimeMillis(),
            endedAtEpochMs = null,
            deviceManufacturer = Build.MANUFACTURER,
            deviceModel = Build.MODEL,
            deviceName = Build.DEVICE,
            appVersion = appVersionProvider(),
            sessionDirectoryName = sessionDirectoryName,
            sensorConfig = sensorConfig.copy(
                observedSensors = sensorRepository.observedSensors(sensorConfig).sorted().toList(),
                userInitiated = captureToggledOnManually
            ),
            exerciseCandidates = candidates
        )
        try {
            sessionDao.insert(session.toEntity())
        } catch (exception: Exception) {
            MotionCaptureCaptureOwnership.release(sessionId)
            throw exception
        }
        activeSession = session
        activeLabel = null
        lastObservedWorkoutState = null
        activeSegment = null
        segmentSequenceIndex = 0
        resetChunkState()
        captureToggledOnManually = false
        withContext(Dispatchers.IO) {
            val sessionDirectory = sessionsRootDirectory().resolve(sessionDirectoryName).apply { mkdirs() }
            initializeEventsFile(sessionDirectory)
            shadow = try {
                ShadowSession(session, Profiles.activeDirectory(context))
            } catch (error: Exception) {
                Log.w(TAG, "Shadow recording unavailable; continuing raw capture", error)
                null
            }
        }
        return true
    }

    private suspend fun syncLabel(
        screenState: WorkoutScreenState,
        newLabel: MotionCaptureLabel?
    ) {
        val session = activeSession ?: return
        val previousLabel = activeLabel
        val previousSegment = activeSegment
        val previousWorkoutState = lastObservedWorkoutState
        lastObservedWorkoutState = screenState.workoutState
        val transitionEpochMs = System.currentTimeMillis()
        val transitionElapsedRealtimeNanos = SystemClock.elapsedRealtimeNanos()
        if (newLabel == null) {
            if (activeSegment != null) {
                flushPendingChunk(session)
            }
            recordExitEvents(previousLabel, previousSegment, transitionEpochMs, transitionElapsedRealtimeNanos, previousWorkoutState)
            closeActiveSegment(transitionEpochMs, transitionElapsedRealtimeNanos)
            activeLabel = null
            return
        }
        if (activeLabel == newLabel && activeSegment != null) {
            return
        }
        if (activeSegment != null) {
            // The buffered tail belongs to the segment being closed: flush while it is still open.
            flushPendingChunk(session)
        }
        recordExitEvents(previousLabel, previousSegment, transitionEpochMs, transitionElapsedRealtimeNanos, previousWorkoutState)
        closeActiveSegment(transitionEpochMs, transitionElapsedRealtimeNanos)
        if (newLabel.kind == MotionCaptureLabelKind.EXERCISE && !newLabel.noRepExpected) {
            repDetector?.reset()
        }
        val startedAtEpochMs = transitionEpochMs
        val startedAtElapsedRealtimeNanos = transitionElapsedRealtimeNanos
        val segment = MotionCaptureSessionEditor.startSegment(
            sessionId = session.id,
            sequenceIndex = segmentSequenceIndex++,
            label = newLabel,
            startedAtEpochMs = startedAtEpochMs,
            startedAtElapsedRealtimeNanos = startedAtElapsedRealtimeNanos
        )
        segmentDao.insert(segment.toEntity())
        activeSegment = segment
        activeLabel = newLabel
        // Samples captured before the first segment existed attach to it now that it is open.
        flushPendingChunk(session)
        recordEnterEvents(previousLabel, newLabel, segment, startedAtEpochMs, startedAtElapsedRealtimeNanos)
    }

    private suspend fun closeActiveSegment(
        endedAtEpochMs: Long,
        endedAtElapsedRealtimeNanos: Long
    ) {
        val segment = activeSegment ?: return
        val updated = MotionCaptureSessionEditor.closeSegment(
            segment = segment,
            endedAtEpochMs = endedAtEpochMs,
            endedAtElapsedRealtimeNanos = endedAtElapsedRealtimeNanos
        )
        segmentDao.insert(updated.toEntity())
        activeSegment = null
    }

    private suspend fun stopCapture(status: MotionCaptureSessionStatus) {
        // Enter the non-cancellable context before waiting for the stop mutex: a cancelled start
        // attempt must still be able to acquire the lock and finalize its partial session.
        withContext(NonCancellable) {
            stopMutex.withLock {
                collectionMutex.withLock { endCollection() }
                stillnessTracker.reset()
                notifyStillness(true)
                val sessionBeforeStop = activeSession
                shadow?.let { current ->
                    shadow = null
                    current.confirmations.close()
                    current.worker.join()
                }
                if (sessionBeforeStop != null) {
                    // Flush while the last segment is still open so the final chunk is attached.
                    flushPendingChunk(sessionBeforeStop)
                }
                val endedAtEpochMs = System.currentTimeMillis()
                val endedAtElapsedRealtimeNanos = SystemClock.elapsedRealtimeNanos()
                recordExitEvents(activeLabel, activeSegment, endedAtEpochMs, endedAtElapsedRealtimeNanos, lastObservedWorkoutState)
                closeActiveSegment(endedAtEpochMs, endedAtElapsedRealtimeNanos)
                activeLabel = null
                val session = activeSession ?: return@withContext
                val emptyFreeformSession =
                    session.sensorConfig.freeform == true && recordedSampleCount == 0
                val updated = session.copy(
                    // Never expose an empty freeform recording as COMPLETED: it would be synced
                    // and appear on the phone as a saved session without any sensor data.
                    status = if (emptyFreeformSession) {
                        MotionCaptureSessionStatus.ABANDONED
                    } else {
                        status
                    },
                    endedAtEpochMs = endedAtEpochMs
                )
                sessionDao.insert(updated.toEntity())
                activeSession = null
                // Remember the just-finalized session so a discard arriving after this stop
                // cleared activeSession can still delete exactly this recording.
                if (session.sensorConfig.freeform == true) {
                    lastFinalizedFreeformSessionId = session.id
                }
                MotionCaptureCaptureOwnership.release(session.id)
                if (!emptyFreeformSession) {
                    try {
                        gzipSessionChunks(session.id, session.sessionDirectoryName)
                    } catch (exception: Exception) {
                        // Chunks stay syncable uncompressed; the caller enqueues the sync.
                        Log.e(TAG, "Chunk finalization failed for session ${session.id}", exception)
                    }
                }
                // Keep the capture marked active until chunk compression and the segment
                // references are final. The recording service publishes SAVED only after this
                // function returns, so a process death cannot expose a COMPLETED session whose
                // files were not yet finalized.
                _uiState.value = _uiState.value.copy(
                    isCapturing = false,
                    isFreeformCapture = false,
                    freeformStartedAtEpochMs = null,
                    activeSessionId = null
                )
                // The session is already finalized and persisted; a review-panel refresh failure
                // must not turn a successful stop into STOP_FAILED and discard its confirmation.
                runCatching { refreshLatestReview() }
                    .onFailure { exception -> Log.w(TAG, "Review refresh failed after stop", exception) }
            }
        }
    }

    /**
     * Completes a freeform session left ACTIVE by process death or an unexpected service stop.
     * Captured chunks are kept, the open segment is closed, and sync is enqueued, so a crash cannot
     * silently lose the recording. A session that died before any chunk reached disk is marked
     * ABANDONED instead of being promoted to an empty COMPLETED recording. Returns the recovered
     * session start time for a non-empty session, if any.
     */
    suspend fun recoverInterruptedFreeformSession(): Long? {
        // The session owned by this coordinator (if any) is live and must stay untouched.
        val liveSessionId = activeSession?.id
        var recoveredStartedAt: Long? = null
        // Scan every ACTIVE row: a newer interrupted workout must not hide an older freeform
        // recording that would otherwise stay ACTIVE (and unsynced) forever.
        for (entity in sessionDao.getByStatus(MotionCaptureSessionStatus.ACTIVE.name)) {
            val session = entity.toRecord()
            if (session.id == liveSessionId || session.id == MotionCaptureCaptureOwnership.owner()) continue
            // Restore the exact segment's references before testing for an empty recording.
            // Structured workout recovery owns its own status; do not complete it here.
            try {
                recoverPendingChunks(session)
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (exception: Exception) {
                Log.e(TAG, "Leaving session ${session.id} recoverable after journal failure", exception)
                continue
            }
            if (session.sensorConfig.freeform != true) continue

            val hasPersistedChunks = hasPersistedChunkData(session)
            val endedAtEpochMs = System.currentTimeMillis()
            val endedAtElapsedRealtimeNanos = SystemClock.elapsedRealtimeNanos()
            segmentDao.getBySessionId(session.id)
                .map { it.toRecord() }
                .filter { it.endedAtEpochMs == null }
                .forEach { segment ->
                    segmentDao.insert(
                        MotionCaptureSessionEditor.closeSegment(
                            segment = segment,
                            endedAtEpochMs = endedAtEpochMs,
                            endedAtElapsedRealtimeNanos = endedAtElapsedRealtimeNanos
                        ).toEntity()
                    )
                }
            sessionDao.insert(
                session.copy(
                    status = interruptedFreeformRecoveryStatus(hasPersistedChunks),
                    endedAtEpochMs = endedAtEpochMs
                ).toEntity()
            )
            if (hasPersistedChunks) {
                recoveredStartedAt = session.startedAtEpochMs
                try {
                    gzipSessionChunks(session.id, session.sessionDirectoryName)
                } catch (exception: Exception) {
                    // One unreadable session must not strand the remaining orphans or skip the sync.
                    Log.e(TAG, "Chunk finalization failed for recovered session ${session.id}", exception)
                }
                Log.w(TAG, "Recovered interrupted freeform session ${session.id}")
            } else {
                Log.w(TAG, "Discarded interrupted empty freeform session ${session.id}")
            }
        }
        // A session may have been marked COMPLETED just before process death, between the chunk
        // rename and the segment-reference update. Finish any such finalization now; the ACTIVE
        // pass above cannot see it.
        var finalizedCompletedSession = false
        for (entity in sessionDao.getByStatus(MotionCaptureSessionStatus.COMPLETED.name)) {
            val session = entity.toRecord()
            if (session.id == liveSessionId) continue
            if (session.sensorConfig.freeform != true) continue
            if (!hasPendingChunkFinalization(session)) continue
            try {
                gzipSessionChunks(session.id, session.sessionDirectoryName)
                finalizedCompletedSession = true
            } catch (exception: Exception) {
                Log.e(TAG, "Completed-session finalization failed for ${session.id}", exception)
            }
        }
        if (recoveredStartedAt != null || finalizedCompletedSession) {
            SensorSessionSyncWorker.enqueue(context)
            refreshLatestReview()
        }
        return recoveredStartedAt
    }

    private suspend fun recoverPendingChunks(session: MotionCaptureSessionRecord) = withContext(Dispatchers.IO) {
        val directory = sessionsRootDirectory().resolve(session.sessionDirectoryName)
        val files = MotionChunkJournal.pending(directory)
        if (files.isEmpty()) return@withContext
        val segments = segmentDao.getBySessionId(session.id).associate { it.id to it.toRecord() }.toMutableMap()
        for (file in files) {
            val pending = MotionChunkJournal.recover(file)
            if (!pending.empty) {
                val segment = segments.getValue(pending.segmentId)
                segments[segment.id] = publishJournal(pending, segment)
            } else {
                pending.retire()
            }
        }
    }

    private suspend fun hasPendingChunkFinalization(
        session: MotionCaptureSessionRecord
    ): Boolean {
        val sessionDirectory = sessionsRootDirectory().resolve(session.sessionDirectoryName)
        val chunkFiles = sessionDirectory.listFiles { file ->
            file.isFile && isChunkDataFile(file.name)
        }.orEmpty()
        if (chunkFiles.isEmpty()) return false
        if (chunkFiles.any { it.name.endsWith(MotionCaptureChunkFormat.FILE_EXTENSION) }) return true
        val referencedNames = segmentDao.getBySessionId(session.id)
            .map { it.toRecord() }
            .flatMap { it.chunkFileNames }
            .toSet()
        // The process-death window is: chunk renamed to .gz, segment row still names the
        // uncompressed file. Reconcile that stale reference.
        return referencedNames.any { name ->
            !sessionDirectory.resolve(name).isFile &&
                sessionDirectory.resolve("$name.gz").isFile
        }
    }

    private fun hasPersistedChunkData(session: MotionCaptureSessionRecord): Boolean {
        val sessionDirectory = sessionsRootDirectory().resolve(session.sessionDirectoryName)
        return sessionDirectory.listFiles { file ->
            file.isFile && isChunkDataFile(file.name)
        }.orEmpty().isNotEmpty()
    }

    private suspend fun gzipSessionChunks(sessionId: UUID, sessionDirectoryName: String) {
        // The rename and the segment references must not be split by cancellation: a DB row
        // pointing at chunk_x.csv while only chunk_x.csv.gz exists would permanently fail sync.
        withContext(NonCancellable + Dispatchers.IO) {
            val sessionDirectory = sessionsRootDirectory().resolve(sessionDirectoryName)
            val chunkFiles = sessionDirectory.listFiles { file ->
                file.isFile && file.name.startsWith("chunk_") &&
                    (file.name.endsWith(".csv") || file.name.endsWith(MotionCaptureChunkFormat.FILE_EXTENSION))
            }.orEmpty()
            chunkFiles.forEach { file -> MotionCaptureChunkCompressor.gzipFile(file) }
            // Always reconcile DB references with what is actually on disk. Besides the normal
            // compression rename, this repairs a session interrupted between the rename and the
            // segment update (a stale ".csv" name pointing only at an existing ".csv.gz").
            segmentDao.getBySessionId(sessionId).forEach { entity ->
                val record = entity.toRecord()
                val updatedNames = record.chunkFileNames.map { name ->
                    val direct = sessionDirectory.resolve(name)
                    when {
                        direct.isFile -> name
                        sessionDirectory.resolve("$name.gz").isFile -> "$name.gz"
                        else -> name
                    }
                }
                if (updatedNames != record.chunkFileNames) {
                    segmentDao.insert(record.copy(chunkFileNames = updatedNames).toEntity())
                }
            }
            repairUnreferencedChunkReferences(sessionDirectory, sessionId)
        }
    }

    /**
     * Re-attaches a chunk that reached disk but never got its segment reference (process death
     * between the write and the Room insert). The owning segment is derived from the chunk's own
     * first timestamp; when no segment clearly contains it, the chunk is left untouched rather
     * than guessed into a segment.
     */
    private suspend fun repairUnreferencedChunkReferences(sessionDirectory: File, sessionId: UUID) {
        val segments = segmentDao.getBySessionId(sessionId).map { it.toRecord() }
        if (segments.isEmpty()) return
        val referencedFileNames = segments
            .flatMap { it.chunkFileNames }
            .flatMap { listOf(it, "$it.gz") }
            .toSet()
        val candidates = sessionDirectory.listFiles { file ->
            file.isFile && isChunkDataFile(file.name) && file.name !in referencedFileNames
        }.orEmpty()
        if (candidates.isEmpty()) return

        val updatedSegments = segments.toMutableList()
        val changedIndices = mutableSetOf<Int>()
        candidates.sortedBy { it.name }.forEach { file ->
            val baseEpochMs = readChunkBaseEpochMs(file) ?: return@forEach
            val owners = updatedSegments.indices.filter { index ->
                val segment = updatedSegments[index]
                val endedAtEpochMs = segment.endedAtEpochMs ?: return@filter false
                baseEpochMs in segment.startedAtEpochMs..endedAtEpochMs
            }
            if (owners.size != 1) return@forEach
            val index = owners.single()
            updatedSegments[index] = MotionCaptureSessionEditor.appendChunkReference(
                updatedSegments[index],
                file.name
            )
            changedIndices += index
        }
        changedIndices.forEach { index -> segmentDao.insert(updatedSegments[index].toEntity()) }
    }

    private fun readChunkBaseEpochMs(file: File): Long? = runCatching {
        val bytes = if (file.name.endsWith(".gz")) {
            GZIPInputStream(FileInputStream(file)).use { it.readBytes() }
        } else {
            file.readBytes()
        }
        MotionCaptureChunkFormat.decode(bytes).firstOrNull()?.epochTimeMs
    }.onFailure { exception ->
        Log.w(TAG, "Skipping orphan chunk that cannot be read: ${file.name}", exception)
    }.getOrNull()

    /**
     * Runs after [flushPendingChunk] released [chunkFlushMutex]; the first low-storage flush has
     * already claimed [lowStorageAbortTriggered]. The stop must be requested even when the abort
     * event cannot be written (the disk is, after all, nearly full).
     */
    private suspend fun abortCaptureForLowStorage(session: MotionCaptureSessionRecord) {
        Log.e(TAG, "Motion capture aborted - low storage (free=${sessionsRootDirectory().usableSpace} bytes)")
        try {
            writeEvent(
                MotionCaptureEventRecord(
                    eventType = MotionCaptureEventType.CAPTURE_ABORTED_LOW_STORAGE,
                    epochTimeMs = System.currentTimeMillis(),
                    elapsedRealtimeNanos = SystemClock.elapsedRealtimeNanos(),
                    notes = "freeBytes=${sessionsRootDirectory().usableSpace}"
                ),
                session.id
            )
        } catch (exception: CancellationException) {
            throw exception
        } catch (exception: Exception) {
            Log.e(TAG, "Could not record low-storage abort event for ${session.id}", exception)
        } finally {
            // A freeform recording is never discardable, even when it aborts on low storage.
            // Terminal finalization must outlive the owning activity/service scope.
            finalizationScope.launch {
                stopCapture(effectiveStopStatus(MotionCaptureSessionStatus.ABANDONED))
            }
        }
    }

    private suspend fun refreshLatestReview() {
        val latest = sessionDao.getLatestByStatus(MotionCaptureSessionStatus.COMPLETED.name) ?: return
        val latestRecord = latest.toRecord()
        val segments = segmentDao.getBySessionId(latest.id).map { it.toRecord() }
        val sessionDirectory = sessionsRootDirectory().resolve(latest.sessionDirectoryName)
        _uiState.value = _uiState.value.copy(
            latestReviewSession = MotionCaptureReviewSession(
                session = latestRecord,
                segments = segments,
                sessionDirectory = sessionDirectory
            )
        )
    }

    private suspend fun startSensorCollection(
        session: MotionCaptureSessionRecord,
        phase: MotionCaptureLabelKind?
    ) {
        val queue = externalSampleChannel ?: MotionSampleInbox(::writeSamples)
        // Install the listener and its cancellation hook together, before returning to
        // a caller whose scope may have been cancelled during registration.
        val sensors = withContext(Dispatchers.Main.immediate) {
            val stream = sensorRepository.register(sensorConfig) { sample ->
                if (!queue.offer(sample)) Log.w(TAG, "Motion sample received after collection stopped")
            }
            registration = stream
            inbox = queue
            if (stream.detectorType != repDetectorSensor) {
                repDetectorSensor = stream.detectorType
                repDetector = repDetectorSensor?.let {
                    RepDetector(subtractGravity = it == MotionSensorType.ACCELEROMETER)
                }
            }
            captureJob = scope.launch(Dispatchers.IO) { queue.consume() }.apply {
                invokeOnCompletion { error ->
                    if (error != null) {
                        stream.close()
                        queue.close()
                    }
                }
            }
            stream.setActiveSet(phase == MotionCaptureLabelKind.EXERCISE)
            queue.setWorkoutPhase(phase, stream.detectorType)
            stream
        }
        // Persist the maximum requested latency, not the obsolete global zero. Serialize
        // with chunk metadata updates so an external HR source cannot be overwritten.
        chunkFlushMutex.withLock {
            val current = activeSession?.takeIf { it.id == session.id } ?: return@withLock
            val config = current.sensorConfig
            if (sensors.maxBatchLatencyMs != config.maxBatchLatencyMs) {
                val updated = current.copy(sensorConfig = config.copy(maxBatchLatencyMs = sensors.maxBatchLatencyMs))
                sessionDao.insert(updated.toEntity())
                activeSession = updated
            }
        }
        _uiState.value = _uiState.value.copy(
            isCapturing = true,
            activeSessionId = session.id
        )
    }

    private suspend fun flushSensorQueue() {
        registration?.flush()
        val writer = captureJob ?: return
        inbox?.afterSamples(writer) {}
    }

    // Called with collectionMutex held. A normal stop must drain both the hardware FIFO and
    // callbacks already queued behind disk writes. Discard explicitly opts out of both.
    private suspend fun endCollection(discard: Boolean = false) = withContext(NonCancellable) {
        val sensors = registration
        val queue = inbox ?: externalSampleChannel
        val writer = captureJob
        if (!discard && writer?.isActive == true) sensors?.flush()
        if (sensors != null) withContext(Dispatchers.Main.immediate) { sensors.close() }
        queue?.close()
        if (discard || inbox == null) writer?.cancelAndJoin() else writer?.join()
        // A cancelled owner may have stopped its writer before terminal finalization.
        if (!discard) queue?.consume()
        externalSampleChannel = null
        registration = null
        inbox = null
        captureJob = null
    }

    private fun notifyStillness(still: Boolean) {
        if (still == lastStillness) return
        lastStillness = still
        onStillnessChanged(still)
    }

    private suspend fun writeSamples(samples: List<MotionSensorSample>) {
        val session = activeSession ?: return
        var index = 0
        while (index < samples.size) {
            // Retain the exact checkpoint boundary, even in the middle of a hardware burst.
            val checkpointDue = chunkFlushMutex.withLock {
                var due: Boolean
                do {
                    val sample = samples[index++]
                    // Preserve gyro in the raw capture, never in the bounded rep buffer.
                    if (sample.sensorType != MotionSensorType.GYROSCOPE) shadow?.window?.add(sample)
                    if (sample.sensorType == repDetectorSensor) {
                        repDetector?.addSample(sample.elapsedRealtimeNanos, sample.x, sample.y, sample.z)
                        notifyStillness(stillnessTracker.addSample(sample.elapsedRealtimeNanos, sample.x, sample.y, sample.z))
                    }
                    pendingChunkSamples.add(sample)
                    writtenSampleCount += 1
                    due = pendingChunkSamples.shouldCheckpoint(sensorConfig.chunkSampleCount)
                } while (!due && index < samples.size)
                due
            }
            if (checkpointDue) flushPendingChunk(session, seal = false)
        }
    }

    /**
     * Checkpoints a freeform running summary (GPS distance + elapsed duration) onto the active
     * freeform session's [MotionCaptureSensorConfig.runSummary] so an early process death keeps
     * the producer's progress recoverable, and a normal stop/export/sync inherits it because the
     * stop path finalizes from the current [activeSession] (sensorConfig is persisted verbatim
     * into the session row's JSON that sync and export read).
     *
     * Ordering uses the coordinator's existing serialization, in the same lock order as
     * [stopCapture] (stopMutex -> chunkFlushMutex), so no reverse-order deadlock is possible:
     * - [stopMutex] keeps the checkpoint out of stop/discard finalization: it either completes
     *   before the finalizing read of [activeSession] (the summary then survives into the final
     *   row) or waits until the session is cleared and performs no write, so a write can never
     *   be launched after finalization or resurrect a discarded row.
     * - [chunkFlushMutex] keeps the read-modify-write atomic against in-flight
     *   [markExternalSensorsObserved] metadata flushes, so the checkpoint never overwrites newer
     *   heart-rate metadata and is never clobbered by a stale-base copy.
     *
     * [sessionId] optionally pins the producer's session: a checkpoint for a session that is no
     * longer active is dropped so it cannot land on a newer recording. Returns true when the
     * summary is persisted on (or already equals) the active freeform session's config.
     */
    suspend fun checkpointFreeformRunSummary(
        totalDistanceMeters: Double,
        durationMillis: Long,
        sessionId: UUID? = null,
        movingDurationMillis: Long? = null,
        movementSource: String? = null,
        movingDistanceMeters: Double? = null,
    ): Boolean {
        require(durationMillis >= 0) { "durationMillis must not be negative" }
        require(totalDistanceMeters.isFinite() && totalDistanceMeters >= 0.0) {
            "totalDistanceMeters must be finite and non-negative"
        }
        require(movingDurationMillis == null || movingDurationMillis >= 0L) {
            "movingDurationMillis must not be negative"
        }
        require(movingDistanceMeters == null ||
            (movingDistanceMeters.isFinite() && movingDistanceMeters >= 0.0)) {
            "movingDistanceMeters must be finite and non-negative"
        }
        return stopMutex.withLock {
            val session = activeSession
            if (session == null ||
                session.sensorConfig.freeform != true ||
                (sessionId != null && session.id != sessionId)
            ) {
                // Finalized (stop/discard cleared the session) or not the producer's recording.
                return@withLock false
            }
            val runSummary = MotionCaptureRunSummary(
                totalDistanceMeters = totalDistanceMeters,
                durationMillis = durationMillis,
                movingDurationMillis = movingDurationMillis,
                movementSource = movementSource,
                movingDistanceMeters = movingDistanceMeters,
            )
            if (session.sensorConfig.runSummary == runSummary) {
                return@withLock true
            }
            val persisted = chunkFlushMutex.withLock flush@{
                // Re-read under the flush lock: a heart-rate metadata flush may have advanced
                // activeSession between the checks above and acquiring this mutex.
                val current = activeSession ?: return@flush false
                if (current.sensorConfig.freeform != true) return@flush false
                if (sessionId != null && current.id != sessionId) return@flush false
                val previous = current.sensorConfig.runSummary
                // Distance/duration are monotonic, but confirmed movement time can still advance
                // after the last GPS fix (delayed/batched step events). Only reject a checkpoint
                // that would move any persisted metric backwards.
                val previousMoving = previous?.movingDurationMillis ?: -1L
                val nextMoving = movingDurationMillis ?: -1L
                if (previous != null &&
                    (previous.durationMillis > durationMillis ||
                        (previous.durationMillis == durationMillis &&
                            previous.totalDistanceMeters > totalDistanceMeters) ||
                        (previous.durationMillis == durationMillis &&
                            previous.totalDistanceMeters == totalDistanceMeters &&
                            previousMoving > nextMoving))
                ) return@flush true
                val updated = current.copy(
                    sensorConfig = current.sensorConfig.copy(runSummary = runSummary)
                )
                sessionDao.insert(updated.toEntity())
                activeSession = updated
                true
            }
            persisted
        }
    }

    suspend fun checkpointFreeformCalories(caloriesKcal: Int, sessionId: UUID): Boolean {
        require(caloriesKcal >= 0)
        return stopMutex.withLock {
            chunkFlushMutex.withLock flush@{
                val session = activeSession ?: return@flush false
                if (session.id != sessionId || session.sensorConfig.freeform != true) return@flush false
                val previous = session.sensorConfig.freeformCaloriesKcal
                if (previous != null && previous >= caloriesKcal) return@flush true
                val updated = session.copy(
                    sensorConfig = session.sensorConfig.copy(freeformCaloriesKcal = caloriesKcal),
                )
                sessionDao.insert(updated.toEntity())
                activeSession = updated
                true
            }
        }
    }

    /** Records are append-only, so a late checkpoint with fewer of them is ignored. */
    suspend fun checkpointFreeformStopwatch(recordsMillis: List<Long>, sessionId: UUID): Boolean =
        stopMutex.withLock {
            chunkFlushMutex.withLock flush@{
                val session = activeSession ?: return@flush false
                if (session.id != sessionId || session.sensorConfig.freeform != true) return@flush false
                val previous = session.sensorConfig.stopwatchRecordsMillis
                if (previous != null && previous.size >= recordsMillis.size) return@flush true
                val updated = session.copy(
                    sensorConfig = session.sensorConfig.copy(stopwatchRecordsMillis = recordsMillis),
                )
                sessionDao.insert(updated.toEntity())
                activeSession = updated
                true
            }
        }

    /**
     * Records only external sensor types that actually delivered samples. HR provenance remains
     * separate from cycling power and never advertises an unobserved stream.
     */
    private suspend fun markExternalSensorsObserved(
        session: MotionCaptureSessionRecord,
        samples: List<MotionSensorSample>,
    ) {
        val heartRateSamples = samples.filter { it.sensorType == MotionSensorType.HEART_RATE }
        val externalTypes = samples.map { it.sensorType }.filter {
            it == MotionSensorType.HEART_RATE || it == MotionSensorType.CYCLING_POWER
        }.toSet()
        if (externalTypes.isEmpty()) return
        val sourceNames = heartRateSamples
            .map { it.source }
            .filter { it != MotionSampleSource.UNSPECIFIED }
            .mapTo(linkedSetOf()) { it.name }
        // Rebase on the live session when it is still the same recording: a concurrent
        // checkpointFreeformRunSummary may have advanced sensorConfig since this flush captured
        // [session]. Copying from the stale reference would silently drop newer metadata
        // (runSummary) with the next insert.
        val base = activeSession?.takeIf { it.id == session.id } ?: session
        val sourcesChanged = observedHeartRateSources.addAll(sourceNames)
        val observed = (
            base.sensorConfig.observedSensors
                ?: sensorRepository.observedSensors(base.sensorConfig)
            ) + externalTypes
        val knownSources = base.sensorConfig.heartRateSources.orEmpty().toSet()
        if (!sourcesChanged &&
            knownSources.containsAll(observedHeartRateSources) &&
            base.sensorConfig.observedSensors.orEmpty().containsAll(externalTypes)
        ) {
            return
        }
        val updated = base.copy(
            sensorConfig = base.sensorConfig.copy(
                observedSensors = observed.distinct().sorted(),
                heartRateSources = observedHeartRateSources.toList().sorted(),
            )
        )
        sessionDao.insert(updated.toEntity())
        activeSession = updated
    }

    private suspend fun recordEnterEvents(
        previousLabel: MotionCaptureLabel?,
        newLabel: MotionCaptureLabel,
        segment: MotionCaptureSegmentRecord,
        epochTimeMs: Long,
        elapsedRealtimeNanos: Long
    ) {
        if (newLabel.kind == MotionCaptureLabelKind.EXERCISE) {
            if (previousLabel?.exerciseId != newLabel.exerciseId) {
                writeEvent(
                    MotionCaptureEventRecord(
                        eventType = MotionCaptureEventType.NEXT_EXERCISE_ENTERED,
                        epochTimeMs = epochTimeMs,
                        elapsedRealtimeNanos = elapsedRealtimeNanos,
                        stateName = newLabel.stateName,
                        exerciseId = newLabel.exerciseId,
                        exerciseName = newLabel.exerciseName,
                        setId = newLabel.setId,
                        setIndex = newLabel.setIndex,
                        exerciseType = newLabel.exerciseType,
                        noRepExpected = newLabel.noRepExpected,
                        segmentId = segment.id
                    ),
                    segment.sessionId
                )
            }
            writeEvent(
                MotionCaptureEventRecord(
                    eventType = MotionCaptureEventType.ENTERED_SET,
                    epochTimeMs = epochTimeMs,
                    elapsedRealtimeNanos = elapsedRealtimeNanos,
                    stateName = newLabel.stateName,
                    exerciseId = newLabel.exerciseId,
                    exerciseName = newLabel.exerciseName,
                    setId = newLabel.setId,
                    setIndex = newLabel.setIndex,
                    exerciseType = newLabel.exerciseType,
                    noRepExpected = newLabel.noRepExpected,
                    segmentId = segment.id
                ),
                segment.sessionId
            )
            if (newLabel.noRepExpected) {
                writeEvent(
                    MotionCaptureEventRecord(
                        eventType = MotionCaptureEventType.TIMER_STARTED,
                        epochTimeMs = epochTimeMs,
                        elapsedRealtimeNanos = elapsedRealtimeNanos,
                        stateName = newLabel.stateName,
                        exerciseId = newLabel.exerciseId,
                        exerciseName = newLabel.exerciseName,
                        setId = newLabel.setId,
                        setIndex = newLabel.setIndex,
                        exerciseType = newLabel.exerciseType,
                        noRepExpected = true,
                        segmentId = segment.id
                    ),
                    segment.sessionId
                )
            }
        } else if (newLabel.kind == MotionCaptureLabelKind.REST) {
            writeEvent(
                MotionCaptureEventRecord(
                    eventType = MotionCaptureEventType.REST_STARTED,
                    epochTimeMs = epochTimeMs,
                    elapsedRealtimeNanos = elapsedRealtimeNanos,
                    stateName = newLabel.stateName,
                    exerciseId = newLabel.exerciseId,
                    exerciseName = newLabel.exerciseName,
                    setId = newLabel.setId,
                    exerciseType = newLabel.exerciseType,
                    noRepExpected = newLabel.noRepExpected,
                    segmentId = segment.id
                ),
                segment.sessionId
            )
        }
    }

    private suspend fun recordExitEvents(
        previousLabel: MotionCaptureLabel?,
        previousSegment: MotionCaptureSegmentRecord?,
        epochTimeMs: Long,
        elapsedRealtimeNanos: Long,
        previousWorkoutState: com.gabstra.myworkoutassistant.shared.workout.state.WorkoutState?
    ) {
        if (previousLabel?.kind != MotionCaptureLabelKind.EXERCISE) {
            return
        }
        writeEvent(
            MotionCaptureEventRecord(
                eventType = MotionCaptureEventType.SET_COMPLETED,
                epochTimeMs = epochTimeMs,
                elapsedRealtimeNanos = elapsedRealtimeNanos,
                stateName = previousLabel.stateName,
                exerciseId = previousLabel.exerciseId,
                exerciseName = previousLabel.exerciseName,
                setId = previousLabel.setId,
                setIndex = previousLabel.setIndex,
                exerciseType = previousLabel.exerciseType,
                noRepExpected = previousLabel.noRepExpected,
                segmentId = previousSegment?.id,
                actualReps = completedSetReps(previousWorkoutState),
                detectedReps = repDetector?.reps
            ),
            previousSegment?.sessionId
        )
        if (previousLabel.noRepExpected) {
            writeEvent(
                MotionCaptureEventRecord(
                    eventType = MotionCaptureEventType.TIMER_FINISHED,
                    epochTimeMs = epochTimeMs,
                    elapsedRealtimeNanos = elapsedRealtimeNanos,
                    stateName = previousLabel.stateName,
                    exerciseId = previousLabel.exerciseId,
                    exerciseName = previousLabel.exerciseName,
                    setId = previousLabel.setId,
                    setIndex = previousLabel.setIndex,
                    exerciseType = previousLabel.exerciseType,
                    noRepExpected = true,
                    segmentId = previousSegment?.id
                ),
                previousSegment?.sessionId
            )
        }
    }

    private suspend fun recordReviewChangedEvent(
        segment: MotionCaptureSegmentRecord,
        notes: String
    ) {
        val label = segment.correctedLabel ?: segment.autoLabel
        writeEvent(
            MotionCaptureEventRecord(
                eventType = MotionCaptureEventType.SEGMENT_REVIEW_CHANGED,
                epochTimeMs = System.currentTimeMillis(),
                elapsedRealtimeNanos = SystemClock.elapsedRealtimeNanos(),
                stateName = label.stateName,
                exerciseId = label.exerciseId,
                exerciseName = label.exerciseName,
                setId = label.setId,
                setIndex = label.setIndex,
                exerciseType = label.exerciseType,
                noRepExpected = label.noRepExpected,
                segmentId = segment.id,
                reviewStatus = segment.reviewStatus,
                notes = notes
            ),
            segment.sessionId
        )
    }

    /** Reps entered for the set that just completed; null for timed sets, skipped data, or non-set states. */
    private fun completedSetReps(state: WorkoutState?): Int? {
        val setData = (state as? WorkoutState.Set)?.currentSetData ?: return null
        return repCount(setData)
    }

    private fun repCount(setData: SetData?): Int? {
        return when (setData) {
            is WeightSetData -> setData.actualReps
            is BodyWeightSetData -> setData.actualReps
            else -> null
        }
    }

    private fun initializeEventsFile(sessionDirectory: File) {
        val eventsFile = sessionDirectory.resolve(eventsFileName)
        if (eventsFile.exists()) {
            return
        }
        eventsFile.writeText(
            "eventType,epochTimeMs,elapsedRealtimeNanos,stateName,exerciseId,exerciseName," +
                "setId,setIndex,exerciseType,noRepExpected,segmentId,reviewStatus,notes,actualReps\n"
        )
    }

    private suspend fun writeEvent(
        event: MotionCaptureEventRecord,
        sessionId: UUID?
    ) {
        val sessionDirectoryName = when {
            activeSession?.id == sessionId -> activeSession?.sessionDirectoryName
            sessionId != null -> sessionDao.getById(sessionId)?.sessionDirectoryName
            else -> null
        } ?: return
        val sessionDirectory = sessionsRootDirectory().resolve(sessionDirectoryName).apply { mkdirs() }
        initializeEventsFile(sessionDirectory)
        withContext(Dispatchers.IO) {
            sessionDirectory.resolve(eventsFileName).appendText(
                listOf(
                    event.eventType.name.lowercase(),
                    event.epochTimeMs.toString(),
                    event.elapsedRealtimeNanos.toString(),
                    csvValue(event.stateName),
                    csvValue(event.exerciseId?.toString()),
                    csvValue(event.exerciseName),
                    csvValue(event.setId?.toString()),
                    csvValue(event.setIndex?.toString()),
                    csvValue(event.exerciseType?.name),
                    event.noRepExpected.toString(),
                    csvValue(event.segmentId?.toString()),
                    csvValue(event.reviewStatus?.name),
                    csvValue(event.notes),
                    event.actualReps?.toString() ?: ""
                ).joinToString(",") + "\n"
            )
        }
    }

    private fun csvValue(value: String?): String {
        if (value.isNullOrEmpty()) {
            return ""
        }
        return "\"${value.replace("\"", "\"\"")}\""
    }

    /**
     * Resets the chunk writer for a new session. It shares [chunkFlushMutex] with [flushPendingChunk]
     * so a flush that is still finishing for the previous session cannot clear or overwrite the
     * counters of the session that is about to start.
     */
    private suspend fun resetChunkState() {
        chunkFlushMutex.withLock {
            pendingChunkSamples.clear()
            currentChunkIndex = 0
            check(publishing == null)
            journal = null
            repDetectorSensor = null
            repDetector = null
            recordedSampleCount = 0
            writtenSampleCount = 0
            observedHeartRateSources.clear()
            lowStorageAbortTriggered = false
        }
    }

    // Called with the flush mutex held, or for an interrupted session with no live writer.
    // Replaying after a crash on either side of the Room insert is idempotent.
    private suspend fun publishJournal(
        pending: MotionChunkJournal,
        segment: MotionCaptureSegmentRecord
    ): MotionCaptureSegmentRecord {
        check(segment.id == pending.segmentId)
        pending.publish()
        val updated = MotionCaptureSessionEditor.appendChunkReference(segment, pending.chunkName)
        segmentDao.insert(updated.toEntity())
        pending.retire()
        return updated
    }

    private suspend fun sealJournal() {
        val pending = journal ?: return
        if (!pending.empty) {
            val task = publishing
            publishing = null
            activeSegment = if (task == null) {
                publishJournal(pending, checkNotNull(activeSegment))
            } else {
                try {
                    task.await()
                } catch (failure: IOException) {
                    Log.w(TAG, "Retrying publication of ${pending.chunkName}", failure)
                    publishJournal(pending, checkNotNull(activeSegment))
                }
            }
        }
        journal = null
    }

    /**
     * Automatic checkpoints append immediately. Explicit flushes (pause, segment switch,
     * stop) also publish any previous tail, even when the last sample hit the exact limit.
     */
    private suspend fun flushPendingChunk(session: MotionCaptureSessionRecord, seal: Boolean = true) {
        withContext(NonCancellable + Dispatchers.IO) {
            val abortForLowStorage = chunkFlushMutex.withLock {
                val samples = pendingChunkSamples.snapshot()
                if (samples.isEmpty()) {
                    if (seal) sealJournal()
                    return@withLock false
                }
                val root = sessionsRootDirectory()
                if (root.usableSpace < MIN_FREE_BYTES_FOR_CAPTURE) {
                    pendingChunkSamples.clear()
                    sealJournal()
                    if (lowStorageAbortTriggered) return@withLock false
                    lowStorageAbortTriggered = true
                    return@withLock true
                }

                val segment = activeSegment
                if (segment == null) {
                    // Pre-segment samples have no stable owner. Keep the existing timestamp
                    // repair path rather than assigning them to a later segment.
                    val name = "chunk_${(++currentChunkIndex).toString().padStart(5, '0')}.bin"
                    writeChunkAtomically(session, name, MotionCaptureChunkFormat.encode(samples))
                } else {
                    if (journal?.canAppend(samples.size) == false) sealJournal()
                    val pending = journal ?: MotionChunkJournal.create(
                        root.resolve(session.sessionDirectoryName), segment.id, ++currentChunkIndex
                    ).also { journal = it }
                    check(pending.segmentId == segment.id)
                    pending.append(samples)
                }
                // Failed appends leave the snapshot buffered. After success the journal
                // owns the data even if publication or the database insert fails.
                check(pendingChunkSamples.commit(samples)) { "Pending chunk changed while flushing" }
                recordedSampleCount += samples.size
                if (seal) {
                    sealJournal()
                } else {
                    val full = journal?.takeIf { it.full }
                    if (full != null) {
                        // Only the immutable full journal leaves the writer. Join it before
                        // reusing the slot, switching segments, pausing or completing.
                        val owner = checkNotNull(activeSegment)
                        publishing = finalizationScope.async { publishJournal(full, owner) }
                    }
                }
                if (samples.any { it.sensorType == MotionSensorType.HEART_RATE ||
                        it.sensorType == MotionSensorType.CYCLING_POWER }) {
                    markExternalSensorsObserved(session, samples)
                }
                false
            }
            // Stopping re-enters the flush path; never request it while holding the mutex.
            if (abortForLowStorage) abortCaptureForLowStorage(session)
        }
    }

    /**
     * Writes the encoded chunk to a temporary file and renames it into place. Recovery therefore
     * never sees a partially written `chunk_*.bin`, and a failed write leaves [encoded] snapshotted
     * samples in the pending buffer.
     */
    private suspend fun writeChunkAtomically(
        session: MotionCaptureSessionRecord,
        chunkFileName: String,
        encoded: ByteArray
    ) {
        withContext(Dispatchers.IO) {
            val directory = sessionsRootDirectory()
                .resolve(session.sessionDirectoryName)
                .apply { mkdirs() }
            val target = directory.resolve(chunkFileName)
            val temporary = directory.resolve("$chunkFileName.tmp")
            try {
                temporary.writeBytes(encoded)
                if (!temporary.renameTo(target)) {
                    throw IOException("Could not move $temporary to $target")
                }
            } finally {
                if (temporary.exists()) {
                    temporary.delete()
                }
            }
        }
    }

    private fun MotionCaptureSessionRecord.toEntity(): MotionCaptureSessionEntity =
        MotionCaptureSessionEntity(
            id = id,
            workoutId = workoutId,
            workoutHistoryId = workoutHistoryId,
            status = status.name,
            startedAtEpochMs = startedAtEpochMs,
            endedAtEpochMs = endedAtEpochMs,
            deviceManufacturer = deviceManufacturer,
            deviceModel = deviceModel,
            deviceName = deviceName,
            appVersion = appVersion,
            sessionDirectoryName = sessionDirectoryName,
            sensorConfigJson = MotionCaptureJson.sensorConfigToJson(this.sensorConfig),
            exerciseCandidatesJson = MotionCaptureJson.candidateListToJson(exerciseCandidates)
        )

    private fun MotionCaptureSessionEntity.toRecord(): MotionCaptureSessionRecord =
        MotionCaptureSessionRecord(
            id = id,
            workoutId = workoutId,
            workoutHistoryId = workoutHistoryId,
            status = MotionCaptureSessionStatus.valueOf(status),
            startedAtEpochMs = startedAtEpochMs,
            endedAtEpochMs = endedAtEpochMs,
            deviceManufacturer = deviceManufacturer,
            deviceModel = deviceModel,
            deviceName = deviceName,
            appVersion = appVersion,
            sessionDirectoryName = sessionDirectoryName,
            sensorConfig = MotionCaptureJson.sensorConfigFromJson(sensorConfigJson),
            exerciseCandidates = MotionCaptureJson.candidateListFromJson(exerciseCandidatesJson)
        )

    private fun MotionCaptureSegmentRecord.toEntity(): MotionCaptureSegmentEntity =
        MotionCaptureSegmentEntity(
            id = id,
            sessionId = sessionId,
            sequenceIndex = sequenceIndex,
            startedAtEpochMs = startedAtEpochMs,
            endedAtEpochMs = endedAtEpochMs,
            startedAtElapsedRealtimeNanos = startedAtElapsedRealtimeNanos,
            endedAtElapsedRealtimeNanos = endedAtElapsedRealtimeNanos,
            stateName = stateName,
            autoLabelJson = MotionCaptureJson.labelToJson(autoLabel),
            correctedLabelJson = correctedLabel?.let(MotionCaptureJson::labelToJson),
            reviewStatus = reviewStatus.name,
            chunkFileNamesJson = MotionCaptureJson.stringListToJson(chunkFileNames)
        )

    private fun MotionCaptureSegmentEntity.toRecord(): MotionCaptureSegmentRecord =
        MotionCaptureSegmentRecord(
            id = id,
            sessionId = sessionId,
            sequenceIndex = sequenceIndex,
            startedAtEpochMs = startedAtEpochMs,
            endedAtEpochMs = endedAtEpochMs,
            startedAtElapsedRealtimeNanos = startedAtElapsedRealtimeNanos,
            endedAtElapsedRealtimeNanos = endedAtElapsedRealtimeNanos,
            stateName = stateName,
            autoLabel = MotionCaptureJson.labelFromJson(autoLabelJson),
            correctedLabel = correctedLabelJson?.let(MotionCaptureJson::labelFromJson),
            reviewStatus = MotionCaptureReviewStatus.valueOf(reviewStatus),
            chunkFileNames = MotionCaptureJson.stringListFromJson(chunkFileNamesJson)
        )
}
