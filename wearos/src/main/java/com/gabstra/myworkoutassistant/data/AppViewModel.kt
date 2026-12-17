package com.gabstra.myworkoutassistant.data

import android.content.Context
import androidx.core.content.edit
import android.widget.Toast
import com.gabstra.myworkoutassistant.R
import androidx.compose.runtime.State
import androidx.compose.runtime.asIntState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.lifecycle.viewModelScope
import com.gabstra.myworkoutassistant.DataLayerListenerService
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.collect
import com.gabstra.myworkoutassistant.MyApplication
import com.gabstra.myworkoutassistant.shared.AppDatabase
import com.gabstra.myworkoutassistant.shared.datalayer.PROFILE_ID_KEY
import com.gabstra.myworkoutassistant.shared.profile.Profiles
import com.gabstra.myworkoutassistant.shared.setdata.EnduranceSetData
import com.gabstra.myworkoutassistant.shared.setdata.TimedDurationSetData
import com.gabstra.myworkoutassistant.shared.setdata.RestSetData
import com.gabstra.myworkoutassistant.shared.ExerciseInfo
import com.gabstra.myworkoutassistant.shared.ExerciseSessionProgression
import com.gabstra.myworkoutassistant.shared.SetHistory
import com.gabstra.myworkoutassistant.shared.setdata.SetData
import com.gabstra.myworkoutassistant.sync.CompletionCorrectionLedger
import com.gabstra.myworkoutassistant.shared.WorkoutHistory
import com.gabstra.myworkoutassistant.screens.LastCompletedSession
import com.gabstra.myworkoutassistant.screens.selectLastCompletedSession
import com.gabstra.myworkoutassistant.shared.WorkoutHistoryOrigin
import com.gabstra.myworkoutassistant.shared.WorkoutHistoryStore
import com.gabstra.myworkoutassistant.shared.WorkoutPlan
import com.gabstra.myworkoutassistant.shared.WorkoutManager
import com.gabstra.myworkoutassistant.shared.WorkoutRecord
import com.gabstra.myworkoutassistant.shared.WorkoutStore
import com.gabstra.myworkoutassistant.shared.WorkoutStoreRepository
import com.gabstra.myworkoutassistant.shared.findWorkoutForHistory
import com.gabstra.myworkoutassistant.shared.initializeSetData
import com.gabstra.myworkoutassistant.shared.workout.ui.WorkoutScreenState
import com.gabstra.myworkoutassistant.shared.workout.ui.WorkoutSessionPhase
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutState
import com.gabstra.myworkoutassistant.shared.viewmodels.WorkoutViewModel
import com.gabstra.myworkoutassistant.shared.workout.model.IncompleteWorkout
import com.gabstra.myworkoutassistant.shared.workout.model.SessionOwnerDevice
import com.gabstra.myworkoutassistant.shared.sets.EnduranceSet
import com.gabstra.myworkoutassistant.shared.sets.RestSet
import com.gabstra.myworkoutassistant.shared.sets.TimedDurationSet
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Superset
import com.gabstra.myworkoutassistant.shared.workout.history.knownStartTimeOrNull
import com.gabstra.myworkoutassistant.shared.datalayer.DataLayerPaths
import com.gabstra.myworkoutassistant.shared.datalayer.DEFAULT_WORKOUT_SESSION_HEARTBEAT_INTERVAL_MS
import com.gabstra.myworkoutassistant.shared.datalayer.WatchWorkoutDefinitionEditIntent
import com.gabstra.myworkoutassistant.shared.datalayer.WorkoutSessionHeartbeat
import com.gabstra.myworkoutassistant.shared.datalayer.WorkoutSessionHeartbeatKeys
import com.gabstra.myworkoutassistant.shared.workout.model.WATCH_SESSION_STATE_RETURNED_HOME
import com.gabstra.myworkoutassistant.sync.PendingWorkoutHistorySyncTracker
import com.gabstra.myworkoutassistant.sync.SensorSessionSyncWorker
import com.gabstra.myworkoutassistant.sync.WearCompletedHistorySyncSender
import com.gabstra.myworkoutassistant.sync.WearDirectHistorySyncClaim
import com.gabstra.myworkoutassistant.sync.WearOutboundWorkoutHistorySyncCoordinator
import com.gabstra.myworkoutassistant.sync.WearWorkoutHistorySyncDecision
import com.gabstra.myworkoutassistant.sync.WearWorkoutHistorySyncReason
import com.gabstra.myworkoutassistant.sync.WearWorkoutLifecycleFlushSource
import com.google.android.gms.wearable.DataClient
import com.google.android.gms.wearable.Node
import com.google.android.gms.wearable.PutDataMapRequest
import com.google.android.gms.tasks.Tasks
import android.util.Log
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.selects.select
import kotlinx.coroutines.withTimeoutOrNull
import kotlinx.coroutines.withContext
import kotlinx.coroutines.sync.withLock
import java.time.LocalDateTime
import java.util.UUID
import com.gabstra.myworkoutassistant.data.checkConnection
import com.gabstra.myworkoutassistant.e2e.E2eRuntimePreferences
import com.gabstra.myworkoutassistant.sync.WorkoutHistoryTransferCoordinator
import com.gabstra.myworkoutassistant.sync.WorkoutHistorySyncWorker
import com.gabstra.myworkoutassistant.sync.resolvePendingHistoryOwners
import com.gabstra.myworkoutassistant.shared.UNASSIGNED_PLAN_NAME
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureExerciseCandidate
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureDetailLevel
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureSampleRate
import com.gabstra.myworkoutassistant.shared.workout.recovery.CalibrationRecoveryChoice
import com.gabstra.myworkoutassistant.shared.workout.recovery.DecodedRecoveryRuntimeSnapshot
import com.gabstra.myworkoutassistant.shared.workout.recovery.RecoveryPromptUiState
import com.gabstra.myworkoutassistant.shared.workout.recovery.RecoveryResumeOptions
import com.gabstra.myworkoutassistant.shared.workout.recovery.RecoveryStateType
import com.gabstra.myworkoutassistant.shared.workout.recovery.TimerRecoveryChoice
import com.gabstra.myworkoutassistant.shared.workout.recovery.WorkoutRecoveryCheckpoint
import com.gabstra.myworkoutassistant.shared.workout.recovery.WorkoutRecoverySnapshotCodec
import com.gabstra.myworkoutassistant.shared.workout.session.SessionResumeOutcome
import com.gabstra.myworkoutassistant.shared.workout.session.WorkoutStartBlocker
import com.gabstra.myworkoutassistant.repository.MotionSensorRepository
import com.gabstra.myworkoutassistant.repository.SamsungHeartRatePreferences
import com.gabstra.myworkoutassistant.services.FreeformRecordingService
import com.gabstra.myworkoutassistant.services.FreeformRecordingState

internal enum class WorkoutHistorySyncRequestMode {
    Debounced,
    Immediate
}

internal fun resolveWorkoutHistorySyncRequestMode(
    currentState: WorkoutState,
    isDone: Boolean
): WorkoutHistorySyncRequestMode? = when {
    isDone -> WorkoutHistorySyncRequestMode.Immediate
    currentState is WorkoutState.Set || currentState is WorkoutState.Rest ->
        WorkoutHistorySyncRequestMode.Debounced
    else -> null
}

internal data class WearActiveSessionSyncState(
    val exerciseId: UUID,
    val setIndex: UInt,
    val sessionState: String
)

internal fun resolveWearActiveSessionSyncState(
    currentState: WorkoutState,
    existingRecord: com.gabstra.myworkoutassistant.shared.WorkoutRecord?
): WearActiveSessionSyncState? = when (currentState) {
    is WorkoutState.Set -> WearActiveSessionSyncState(
        exerciseId = currentState.exerciseId,
        setIndex = currentState.setIndex,
        sessionState = currentState::class.simpleName ?: "Set"
    )
    is WorkoutState.CalibrationLoadSelection -> WearActiveSessionSyncState(
        exerciseId = currentState.exerciseId,
        setIndex = currentState.setIndex,
        sessionState = currentState::class.simpleName ?: "CalibrationLoadSelection"
    )
    is WorkoutState.CalibrationRIRSelection -> WearActiveSessionSyncState(
        exerciseId = currentState.exerciseId,
        setIndex = currentState.setIndex,
        sessionState = currentState::class.simpleName ?: "CalibrationRIRSelection"
    )
    is WorkoutState.AutoRegulationRIRSelection -> WearActiveSessionSyncState(
        exerciseId = currentState.exerciseId,
        setIndex = currentState.setIndex,
        sessionState = currentState::class.simpleName ?: "AutoRegulationRIRSelection"
    )
    is WorkoutState.Rest -> {
        val fallbackRecord = existingRecord ?: return null
        WearActiveSessionSyncState(
            exerciseId = currentState.exerciseId ?: fallbackRecord.exerciseId,
            setIndex = fallbackRecord.setIndex,
            sessionState = currentState::class.simpleName ?: "Rest"
        )
    }
    else -> null
}

internal enum class WearDiscardTargetSource {
    CurrentHistory,
    MemoryRecord,
    DatabaseRecord,
    RecoveryCheckpoint
}

internal data class WearDiscardTarget(
    val workoutId: UUID,
    val workoutHistoryId: UUID,
    val source: WearDiscardTargetSource
)

/**
 * Resolves the exact session to discard. The history id is authoritative: deleting by workout id
 * could remove a different session of the same workout version.
 */
internal fun resolveWearDiscardTarget(
    selectedWorkoutId: UUID,
    currentWorkoutHistory: WorkoutHistory?,
    workoutRecord: WorkoutRecord?,
    persistedRecord: WorkoutRecord?,
    checkpoint: WorkoutRecoveryCheckpoint?
): WearDiscardTarget? {
    currentWorkoutHistory?.let { history ->
        return WearDiscardTarget(
            workoutId = history.workoutId,
            workoutHistoryId = history.id,
            source = WearDiscardTargetSource.CurrentHistory
        )
    }
    workoutRecord?.let { record ->
        return WearDiscardTarget(
            workoutId = record.workoutId,
            workoutHistoryId = record.workoutHistoryId,
            source = WearDiscardTargetSource.MemoryRecord
        )
    }
    persistedRecord?.let { record ->
        return WearDiscardTarget(
            workoutId = record.workoutId,
            workoutHistoryId = record.workoutHistoryId,
            source = WearDiscardTargetSource.DatabaseRecord
        )
    }
    val checkpointWorkoutHistoryId = checkpoint?.workoutHistoryId
    if (checkpoint != null &&
        checkpoint.workoutId == selectedWorkoutId &&
        checkpointWorkoutHistoryId != null
    ) {
        return WearDiscardTarget(
            workoutId = checkpoint.workoutId,
            workoutHistoryId = checkpointWorkoutHistoryId,
            source = WearDiscardTargetSource.RecoveryCheckpoint
        )
    }
    return null
}

/**
 * Checkpoints are single-slot. Only clear one when it belongs to the discarded session, so a
 * discard cannot destroy recovery state for another session.
 */
internal fun shouldClearRecoveryCheckpointForDiscardedWorkout(
    checkpoint: WorkoutRecoveryCheckpoint?,
    target: WearDiscardTarget
): Boolean = checkpoint == null ||
    checkpoint.workoutHistoryId == target.workoutHistoryId ||
    (checkpoint.workoutHistoryId == null && checkpoint.workoutId == target.workoutId)

open class AppViewModel : WorkoutViewModel() {
    private val _completionRecoveryPending = MutableStateFlow<List<UUID>>(emptyList())
    val completionRecoveryPending = _completionRecoveryPending.asStateFlow()
    private val _completionRecoveryNeedsExplicitApply = MutableStateFlow(false)
    val completionRecoveryNeedsExplicitApply = _completionRecoveryNeedsExplicitApply.asStateFlow()
    private var completionRecoveryProfile: String? = null

    fun setCompletionRecoveryPending(profile: String, ids: List<UUID>, needsExplicitApply: Boolean = false) {
        completionRecoveryProfile = profile
        _completionRecoveryPending.value = ids
        _completionRecoveryNeedsExplicitApply.value = needsExplicitApply
    }

    private data class RecoveryReload(
        val repository: WorkoutStoreRepository,
        val store: WorkoutStore,
        val unresolved: List<UUID>,
        val needsExplicitApply: Boolean,
    )

    fun resolveCompletionRecovery(context: Context, keepCurrent: Boolean) {
        val profile = completionRecoveryProfile ?: return
        val ids = _completionRecoveryPending.value
        viewModelScope.launch {
            val (remaining, store, needsExplicitApply) = withContext(Dispatchers.IO) {
                val repository = WorkoutStoreRepository(Profiles.directory(context, profile).apply { mkdirs() }, context.filesDir)
                val service = com.gabstra.myworkoutassistant.shared.workout.persistence.CompletionRecoveryService.forDatabase(AppDatabase.getDatabase(context, profile), repository)
                if (keepCurrent) service.keepCurrentWorkout(ids)
                // Safe retry only: legacy ambiguous rows stay pending for an explicit choice.
                val pending = service.recoverPending()
                Triple(pending, repository.getWorkoutStore(), service.hasAmbiguousLegacyPending())
            }
            if (Profiles.activeProfileId(context) == profile) {
                _completionRecoveryPending.value = remaining
                _completionRecoveryNeedsExplicitApply.value = needsExplicitApply
                updateWorkoutStore(store)
            }
        }
    }

    /**
     * Explicit user choice to apply the recorded session, including ambiguous legacy rows whose
     * values may overwrite edits made after the session finished.
     */
    fun applyCompletionRecovery(context: Context) {
        val profile = completionRecoveryProfile ?: return
        viewModelScope.launch {
            val (remaining, store, needsExplicitApply) = withContext(Dispatchers.IO) {
                val repository = WorkoutStoreRepository(Profiles.directory(context, profile).apply { mkdirs() }, context.filesDir)
                val service = com.gabstra.myworkoutassistant.shared.workout.persistence.CompletionRecoveryService.forDatabase(AppDatabase.getDatabase(context, profile), repository)
                val pending = service.recoverPending(allowLegacyApply = true)
                Triple(pending, repository.getWorkoutStore(), service.hasAmbiguousLegacyPending())
            }
            if (Profiles.activeProfileId(context) == profile) {
                _completionRecoveryPending.value = remaining
                _completionRecoveryNeedsExplicitApply.value = needsExplicitApply
                updateWorkoutStore(store)
            }
        }
    }

    companion object {
        private const val TAG = "AppViewModel"
        private const val WORKOUT_SYNC_LOG_TAG = "WorkoutSync"
        private val RECOVERY_PROMPT_WINDOW_MS = java.util.concurrent.TimeUnit.HOURS.toMillis(6)
        private const val SYNC_TIMEOUT_MS = 10_000L
        private const val DEFAULT_WORKOUT_HISTORY_SYNC_DEBOUNCE_MS = 1_000L
        private const val RUNTIME_SNAPSHOT_TIMER_DEBOUNCE_MS = 5_000L
    }

    override fun persistStructuredSessionCalories(historyId: UUID, totalKcal: Double) {
        applicationContext?.getSharedPreferences("structured_session_calories", Context.MODE_PRIVATE)
            ?.edit()?.putString("historyId", historyId.toString())
            ?.putLong("totalBits", totalKcal.toRawBits())?.apply()
    }

    override fun loadStructuredSessionCalories(historyId: UUID): Double? {
        val prefs = applicationContext?.getSharedPreferences("structured_session_calories", Context.MODE_PRIVATE)
            ?: return null
        if (prefs.getString("historyId", null) != historyId.toString() || !prefs.contains("totalBits")) return null
        return Double.fromBits(prefs.getLong("totalBits", 0L)).takeIf { it.isFinite() && it >= 0.0 }
    }

    private var applicationContext: android.content.Context? = null
    private var lastCheckpointFingerprint: String? = null
    private var lastSynchronousRecoveryWriteSucceeded = true
    private var lastRuntimeSnapshotFingerprintBase: String? = null
    private var lastRuntimeSnapshotPersistedAtMs = 0L
    private var forceSyncRecoveryWrite = false
    private var pendingPostRecoveryTimerReanchor = false
    private var pendingRecoveryCheckpoint: WorkoutRecoveryCheckpoint? = null
    private var pendingRecoveryResumeOptions: RecoveryResumeOptions = RecoveryResumeOptions()
    private var workoutSessionHeartbeatJob: Job? = null
    private var activeDirectSyncJob: Job? = null
    private var activeDirectSyncClaim: WearDirectHistorySyncClaim? = null
    private var motionCaptureCoordinator: MotionCaptureCoordinator? = null
    private var sessionCommandJob: Job? = null
    private var profileIndexObserver: AutoCloseable? = null
    private var loadedWorkoutStoreProfileId: String? = null
    private var profileReloadJob: Job? = null

    /** Pending sync: transactionId -> workoutHistoryId. Cleared on process death; those histories stay unsynced and retry at start. */
    private data class PendingRevision(val id: UUID, val bases: List<String>?)
    private val pendingSyncTransactions = java.util.concurrent.ConcurrentHashMap<String, PendingRevision>()

    private val _isRunningControlsDialogOpen = MutableStateFlow(false)
    val isRunningControlsDialogOpen = _isRunningControlsDialogOpen.asStateFlow()

    fun openRunningControlsDialog() {
        _isRunningControlsDialogOpen.value = true
    }

    fun closeRunningControlsDialog() {
        _isRunningControlsDialogOpen.value = false
    }

    private val _isSetStopControlsDialogOpen = MutableStateFlow(false)
    val isSetStopControlsDialogOpen = _isSetStopControlsDialogOpen.asStateFlow()

    fun openSetStopControlsDialog() {
        _isSetStopControlsDialogOpen.value = true
    }

    fun closeSetStopControlsDialog() {
        _isSetStopControlsDialogOpen.value = false
    }

    fun initApplicationContext(context: android.content.Context) {
        applicationContext = context.applicationContext
        observeProfileChanges(context.applicationContext)
        _alertSoundEnabled.value = AlertSoundPreferences.isEnabled(context.applicationContext)
        _calorieDisplayEnabled.value = CalorieDisplayPreferences.isEnabled(context.applicationContext)
        _useSamsungHeartRate.value = SamsungHeartRatePreferences.isSamsungHeartRateEnabled(context.applicationContext)
        (context.applicationContext as? MyApplication)?.coroutineExceptionHandler?.let {
            coroutineExceptionHandler = it
        }
        if (motionCaptureCoordinator == null) {
            val appContext = context.applicationContext
            motionCaptureCoordinator = MotionCaptureCoordinator(
                context = appContext,
                appDatabase = AppDatabase.getDatabase(appContext),
                sensorRepository = MotionSensorRepository(appContext),
                scope = viewModelScope,
                activeWorkoutHistoryIdProvider = { currentWorkoutHistory?.id ?: _workoutRecord?.workoutHistoryId },
                profileSampleRateProvider = { workoutStore.motionCaptureSampleRate },
                appVersionProvider = {
                    runCatching {
                        val packageInfo = appContext.packageManager.getPackageInfo(appContext.packageName, 0)
                        packageInfo.versionName ?: packageInfo.longVersionCode.toString()
                    }.getOrDefault("unknown")
                },
                onStillnessChanged = { still -> registerMotionStillness(still) }
            )
        }
        if (sessionCommandJob == null) {
            sessionCommandJob = viewModelScope.launch {
                WorkoutSessionCommandBus.commands.collect { command ->
                    applySessionCommand(command)
                }
            }
        }
    }

    /**
     * Reloads the active profile's store and database bindings when the profile index changes.
     *
     * The picker recreates the Activity, which already reloads everything. This observer is the
     * safety net for a delayed/blocked recreation and the only path that can refresh the data
     * without dropping an already visible home screen. It deliberately does nothing while a
     * workout or recording owns state from the previous profile.
     */
    private fun observeProfileChanges(context: Context) {
        if (profileIndexObserver != null) return
        loadedWorkoutStoreProfileId = Profiles.activeProfileId(context)
        profileIndexObserver = Profiles.observeProfileIndex(context) { index ->
            val nextProfileId = index.activeProfileId
            val hasActiveSession = hasActiveWorkoutOrRecordingSession()
            if (shouldReloadProfileScopedData(
                    loadedProfileId = loadedWorkoutStoreProfileId,
                    nextProfileId = nextProfileId,
                    hasActiveSession = hasActiveSession,
                )
            ) {
                reloadProfileScopedState(context, nextProfileId)
            } else if (hasActiveSession && nextProfileId != loadedWorkoutStoreProfileId) {
                Log.w(
                    TAG,
                    "Keeping loaded profile $loadedWorkoutStoreProfileId while a session is active",
                )
            }
        }
    }

    private fun hasActiveWorkoutOrRecordingSession(): Boolean =
        currentWorkoutHistory != null ||
            hasWorkoutRecord.value ||
            sessionPhase.value == WorkoutSessionPhase.ACTIVE ||
            FreeformRecordingService.state.value.isActive

    private fun reloadProfileScopedState(context: Context, profileId: String) {
        profileReloadJob?.cancel()
        profileReloadJob = viewModelScope.launch {
            try {
                val (repository, store, unresolved, needsExplicitApply) = withContext(Dispatchers.IO) {
                    val activeRepository = WorkoutStoreRepository(Profiles.directory(context, profileId).apply { mkdirs() }, context.filesDir)
                    val service = com.gabstra.myworkoutassistant.shared.workout.persistence.CompletionRecoveryService.forDatabase(AppDatabase.getDatabase(context, profileId), activeRepository)
                    val pending = service.recoverPending()
                    RecoveryReload(activeRepository, activeRepository.getWorkoutStore(), pending, service.hasAmbiguousLegacyPending())
                }
                // A later switch may have superseded this reload while it was reading.
                if (Profiles.activeProfileId(context) != profileId) return@launch
                setCompletionRecoveryPending(profileId, unresolved, needsExplicitApply)
                initExerciseHistoryDao(context)
                initRestHistoryDao(context)
                initWorkoutHistoryDao(context)
                initWorkoutScheduleDao(context)
                initWorkoutRecordDao(context)
                initExerciseInfoDao(context)
                initExerciseSessionProgressionDao(context)
                initWorkoutStoreRepository(repository)
                updateWorkoutStore(store)
                loadedWorkoutStoreProfileId = profileId
            } catch (exception: Exception) {
                Log.e(TAG, "Failed to reload profile $profileId data", exception)
            }
        }
    }

    override fun onCleared() {
        profileIndexObserver?.close()
        profileIndexObserver = null
        profileReloadJob?.cancel()
        super.onCleared()
    }

    /**
     * Applies a phone-sent setting change. The watch stays authoritative: only the workout that is
     * actually running may be changed, and stale commands are dropped.
     */
    private fun applySessionCommand(command: com.gabstra.myworkoutassistant.shared.datalayer.WorkoutSessionCommand) {
        if (!command.isFresh()) {
            Log.d(TAG, "Ignoring stale session command ${command.type} from ${command.sentAtEpochMs}")
            return
        }
        val runningWorkoutId = selectedWorkout.value.id
        if (command.workoutId != null && command.workoutId != runningWorkoutId) {
            Log.d(TAG, "Ignoring session command for workout ${command.workoutId}, running $runningWorkoutId")
            return
        }
        when (command.type) {
            com.gabstra.myworkoutassistant.shared.datalayer.WorkoutSessionCommandType.MOTION_CAPTURE ->
                setMotionCaptureEnabledForSession(command.enabled)
        }
    }

    val motionCaptureUiState: StateFlow<MotionCaptureUiState>
        get() = motionCaptureCoordinator?.uiState ?: MutableStateFlow(MotionCaptureUiState()).asStateFlow()

    fun setMotionCaptureEnabledForSession(enabled: Boolean) {
        motionCaptureCoordinator?.setSessionCollectionEnabled(enabled)
    }

    fun setMotionCaptureDetailLevelForSession(level: MotionCaptureDetailLevel) {
        motionCaptureCoordinator?.setSessionDetailLevel(level)
    }

    fun setMotionCaptureSampleRateForSession(rate: MotionCaptureSampleRate) {
        motionCaptureCoordinator?.setSessionSampleRate(rate)
    }

    fun startFreeformMotionCapture() {
        startFreeformRecording()
    }

    fun stopFreeformMotionCapture() {
        stopFreeformRecording()
    }

    /**
     * Freeform recording outlives the activity, so the capture runs in
     * [FreeformRecordingService] rather than in this ViewModel's scope.
     */
    fun startFreeformRecording() {
        // One sensor capture at a time: an active workout capture owns the sensors.
        // A paused workout keeps its session ACTIVE (isCapturing is false), so check the session
        // id too; the service's coordinator performs the authoritative ownership check.
        val captureState = motionCaptureCoordinator?.uiState?.value
        if (captureState?.isCapturing == true || captureState?.activeSessionId != null) return
        if (FreeformRecordingService.state.value.isActive) return
        applicationContext?.let(FreeformRecordingService::start)
    }

    fun stopFreeformRecording() {
        applicationContext?.let(FreeformRecordingService::stop)
    }

    val freeformRecordingUiState: StateFlow<FreeformRecordingState>
        get() = FreeformRecordingService.state

    private val _openFreeformRecordingRequest = MutableStateFlow(false)
    val openFreeformRecordingRequest: StateFlow<Boolean> = _openFreeformRecordingRequest.asStateFlow()

    fun requestOpenFreeformRecording() {
        _openFreeformRecordingRequest.value = true
    }

    fun consumeOpenFreeformRecordingRequest() {
        _openFreeformRecordingRequest.value = false
    }

    /** Called on app launch; skips a live service-owned session. */
    suspend fun recoverInterruptedFreeformRecording(): Long? {
        if (FreeformRecordingService.state.value.isActive) return null
        return motionCaptureCoordinator?.recoverInterruptedFreeformSession()
    }

    suspend fun pauseMotionCaptureForBackground() {
        motionCaptureCoordinator?.onPaused()
    }

    /** Only explicit confirmations, not lifecycle flushes or add-set actions, are labels. */
    fun storeConfirmedSet() {
        val state = workoutState.value as? WorkoutState.Set
        if (state != null) recordShadowConfirmation(state)
        storeSetData()
    }

    private fun recordShadowConfirmation(state: WorkoutState.Set) {
        try {
            val exercise = exercisesById[state.exerciseId] ?: return
            val history = latestSetHistoriesByExerciseId[state.exerciseId].orEmpty()
                .firstOrNull { !it.skipped && it.workoutHistoryId != currentWorkoutHistory?.id &&
                    (it.setId == state.set.id || it.order == state.setIndex) }
            motionCaptureCoordinator?.recordShadowConfirmation(state, exercise, history?.setData)
        } catch (error: Exception) {
            Log.w(TAG, "Shadow recording unavailable", error)
        }
    }

    suspend fun stopMotionCaptureForExit() {
        motionCaptureCoordinator?.onWorkoutExited()
    }

    suspend fun confirmMotionCaptureSegment(segmentId: UUID) {
        motionCaptureCoordinator?.confirmSegment(segmentId)
    }

    suspend fun relabelMotionCaptureSegment(
        segmentId: UUID,
        candidate: MotionCaptureExerciseCandidate
    ) {
        motionCaptureCoordinator?.relabelSegment(segmentId, candidate)
    }

    suspend fun markMotionCaptureSegmentRest(segmentId: UUID) {
        motionCaptureCoordinator?.markSegmentRest(segmentId)
    }

    suspend fun dropMotionCaptureSegment(segmentId: UUID) {
        motionCaptureCoordinator?.dropSegment(segmentId)
    }

    suspend fun exportLatestMotionCaptureSession(): String? =
        motionCaptureCoordinator?.exportLatestReviewSession()

    fun setAlertSoundEnabled(enabled: Boolean) {
        val context = applicationContext ?: return
        if (_alertSoundEnabled.value == enabled) return
        AlertSoundPreferences.setEnabled(context, enabled)
        _alertSoundEnabled.value = enabled
        rebuildScreenState()
    }

    fun setCalorieDisplayEnabled(enabled: Boolean) {
        val context = applicationContext ?: return
        if (_calorieDisplayEnabled.value == enabled) return
        CalorieDisplayPreferences.setEnabled(context, enabled)
        _calorieDisplayEnabled.value = enabled
    }

    fun setUseSamsungHeartRate(enabled: Boolean) {
        val context = applicationContext ?: return
        if (_useSamsungHeartRate.value == enabled) return
        SamsungHeartRatePreferences.setSamsungHeartRateEnabled(context, enabled)
        _useSamsungHeartRate.value = enabled
    }
    private fun checkpointStore(): WorkoutRecoveryCheckpointStore? {
        val context = applicationContext ?: return null
        return WorkoutRecoveryCheckpointStore(context)
    }

    private fun applicationScope() =
        (applicationContext as? MyApplication)?.applicationScope

    private fun getPendingWorkoutHistoryIds(context: Context): Set<UUID> {
        return PendingWorkoutHistorySyncTracker.getPendingIds(context)
    }

    private fun enqueuePendingWorkoutHistoryId(context: Context, id: UUID) {
        PendingWorkoutHistorySyncTracker.enqueue(context, id)
    }

    private fun dequeuePendingWorkoutHistoryId(context: Context, id: UUID) {
        PendingWorkoutHistorySyncTracker.dequeue(context, id)
    }

    private fun registerPendingSyncTransaction(transactionId: String, id: UUID, bases: List<String>?) {
        pendingSyncTransactions[transactionId] = PendingRevision(id, bases)
    }

    fun markHistorySyncedForTransaction(transactionId: String?) {
        val revision = pendingSyncTransactions.remove(transactionId ?: return) ?: return
        val ctx = applicationContext ?: return
        PendingWorkoutHistorySyncTracker.acknowledge(ctx, revision.id, revision.bases)
    }

    internal suspend fun correctCompletedSet(context: Context, row: SetHistory, data: SetData): List<SetHistory> =
        withContext(NonCancellable + Dispatchers.Main) {
            require(com.gabstra.myworkoutassistant.screens.canEditCompletedSet(row))
            val ctx = context.applicationContext
            val rows = persistCompletedSetCorrection(AppDatabase.getDatabase(ctx), row, data) { id, digest ->
                CompletionCorrectionLedger.record(ctx, id, digest)
            }
            requestImmediateWorkoutHistorySync(ctx, row.workoutHistoryId)
            rows
        }

    private var dataClient: DataClient? = null
    var phoneNode by mutableStateOf<Node?>(null)

    // Debouncer for batching rapid sync operations
    private val syncDebouncer by lazy {
        WearOSSyncDebouncer(
            viewModelScope,
            debounceDelayMs = resolveWorkoutHistorySyncDebounceMs()
        )
    }

    val isPhoneConnectedAndHasApp: Boolean
        get() = phoneNode != null

    fun initDataClient(client: DataClient) {
        dataClient = client
    }

    private fun resolveWorkoutHistorySyncDebounceMs(): Long {
        val context = applicationContext
        return if (context != null) {
            E2eRuntimePreferences.getWorkoutHistorySyncDebounceMs(context)
                ?: DEFAULT_WORKOUT_HISTORY_SYNC_DEBOUNCE_MS
        } else {
            DEFAULT_WORKOUT_HISTORY_SYNC_DEBOUNCE_MS
        }
    }

    private val _executeStartWorkout = mutableStateOf<UUID?>(null)
    val executeStartWorkout: State<UUID?> = _executeStartWorkout

    // Method to trigger the action
    fun triggerStartWorkout(globalId: UUID) {
        _executeStartWorkout.value = globalId
    }

    // Method to reset/consume the action
    fun consumeStartWorkout() {
        _executeStartWorkout.value = null
    }

    private val _showRecoveryPrompt = mutableStateOf(false)
    val showRecoveryPrompt: State<Boolean> = _showRecoveryPrompt

    private val _recoveryWorkout = mutableStateOf<IncompleteWorkout?>(null)
    val recoveryWorkout: State<IncompleteWorkout?> = _recoveryWorkout
    private val _recoveryPromptUiState = mutableStateOf(RecoveryPromptUiState())
    internal val recoveryPromptUiState: State<RecoveryPromptUiState> = _recoveryPromptUiState

    private val _showRecoveredWorkoutNotice = mutableStateOf(false)
    val showRecoveredWorkoutNotice: State<Boolean> = _showRecoveredWorkoutNotice
    private val _suppressWorkoutNotification = MutableStateFlow(false)
    val suppressWorkoutNotification: StateFlow<Boolean> = _suppressWorkoutNotification.asStateFlow()

    fun setWorkoutNotificationSuppressed(suppressed: Boolean) {
        _suppressWorkoutNotification.value = suppressed
    }

    /**
     * Incremented whenever an external-sync rehydration is rejected so the UI can leave the
     * now session-less workout screen while the persisted record/checkpoint is preserved.
     */
    private val _sessionRehydrateRejectedEvent = MutableStateFlow(0L)
    val sessionRehydrateRejectedEvent: StateFlow<Long> = _sessionRehydrateRejectedEvent.asStateFlow()

    private var skipNextResumeLastState = false
    private val _alertSoundEnabled = mutableStateOf(AlertSoundPreferences.DEFAULT_ALERT_SOUND_ENABLED)
    val alertSoundEnabled: State<Boolean> = _alertSoundEnabled

    private val _calorieDisplayEnabled = mutableStateOf(CalorieDisplayPreferences.DEFAULT_CALORIES_ENABLED)
    val calorieDisplayEnabled: State<Boolean> = _calorieDisplayEnabled

    private val _useSamsungHeartRate = mutableStateOf(SamsungHeartRatePreferences.DEFAULT_USE_SAMSUNG_HEART_RATE)
    val useSamsungHeartRate: State<Boolean> = _useSamsungHeartRate

    fun consumeRecoveredWorkoutNotice() {
        _showRecoveredWorkoutNotice.value = false
    }

    fun consumeSkipNextResumeLastState(): Boolean {
        val shouldSkip = skipNextResumeLastState
        skipNextResumeLastState = false
        return shouldSkip
    }

    internal fun showRecoveryPrompt(
        incompleteWorkout: IncompleteWorkout,
        checkpoint: WorkoutRecoveryCheckpoint?
    ) {
        val showCalibrationOptions = checkpoint?.isCalibrationSetExecution == true ||
            checkpoint?.stateType == RecoveryStateType.CALIBRATION_LOAD ||
            checkpoint?.stateType == RecoveryStateType.CALIBRATION_RIR ||
            checkpoint?.stateType == RecoveryStateType.AUTO_REGULATION_RIR
        val showTimerOptions = !showCalibrationOptions && shouldShowTimerOptions(checkpoint, incompleteWorkout.workoutId)
        val exerciseName = resolveRecoveryExerciseName(incompleteWorkout, checkpoint)

        _recoveryPromptUiState.value = RecoveryPromptUiState(
            workoutName = incompleteWorkout.workoutName,
            exerciseName = exerciseName.orEmpty(),
            workoutStartTime = incompleteWorkout.workoutHistory.knownStartTimeOrNull(),
            showTimerOptions = showTimerOptions,
            showCalibrationOptions = showCalibrationOptions
        )
        _recoveryWorkout.value = incompleteWorkout
        _showRecoveryPrompt.value = true
        pendingRecoveryCheckpoint = checkpoint
    }

    fun dismissRecoveryPrompt() {
        val context = applicationContext ?: return
        val historyId = _recoveryWorkout.value?.workoutHistory?.id ?: return
        checkpointStore()?.setDismissed(Profiles.activeProfileId(context), historyId, true)
        clearRecoveryPromptState()
    }

    fun hideRecoveryPrompt() {
        clearRecoveryPromptUiState()
    }

    internal fun setPendingRecoveryResumeOptions(options: RecoveryResumeOptions) {
        pendingRecoveryResumeOptions = options
    }

    override fun prepareResumeWorkout(workoutId: UUID, workoutHistoryId: UUID) {
        super.prepareResumeWorkout(workoutId, workoutHistoryId)
        if (selectedWorkout.value.usesExternalHeartRateDevice) {
            markPreparingDataLoaded()
        } else {
            enterResumingPhase()
        }
        rebuildScreenState()
        clearRecoveryPromptUiState()
    }

    fun prepareResumeWorkout(incompleteWorkout: IncompleteWorkout) {
        prepareResumeWorkout(incompleteWorkout.workoutId, incompleteWorkout.workoutHistory.id)
    }

    private fun clearRecoveryPromptState() {
        clearRecoveryPromptUiState()
        pendingRecoveryCheckpoint = null
        pendingRecoveryResumeOptions = RecoveryResumeOptions()
    }

    private fun clearRecoveryPromptUiState() {
        _showRecoveryPrompt.value = false
        _recoveryWorkout.value = null
        _recoveryPromptUiState.value = RecoveryPromptUiState()
    }

    internal fun getSavedRecoveryCheckpoint(): WorkoutRecoveryCheckpoint? {
        return checkpointStore()?.load()
    }

    fun clearRecoveryCheckpoint() {
        checkpointStore()?.clear()
        lastCheckpointFingerprint = null
        clearRuntimeSnapshotPersistenceTracking()
        clearRecoveryPromptState()
    }

    // Activity recreation retains the ViewModel. A foreground return is not a new interruption.
    private var launchRecoveryChecked = false

    internal suspend fun maybeShowRecoveryPromptOnLaunch() {
        val context = applicationContext ?: return
        if (launchRecoveryChecked || hasActiveWorkoutOrRecordingSession()) return
        val profile = Profiles.activeProfileId(context)
        val store = WorkoutRecoveryCheckpointStore(context)
        val checkpoint = store.load()
        val candidate = withContext(Dispatchers.IO) {
            resolveIncompleteWorkoutForRecovery(context, profile, store, checkpoint)
        }
        if (profile != Profiles.activeProfileId(context) || hasActiveWorkoutOrRecordingSession()) return
        launchRecoveryChecked = true
        // A saved record is not a running workout. Explicit resume sets this flag again.
        clearWorkoutInProgressFlag()
        if (candidate == null) return
        val matchingCheckpoint = checkpoint?.takeIf {
            it.workoutId == candidate.workoutId &&
                (it.workoutHistoryId == null || it.workoutHistoryId == candidate.workoutHistory.id)
        }
        // A notification for this same workout must not auto-resume it after Dismiss.
        val requested = executeStartWorkout.value
        if (requested != null) {
            val target = workoutStore.workouts.firstOrNull { it.globalId == requested }
            if (target?.id != candidate.workoutId) return
            consumeStartWorkout()
        }
        if (!openFreeformRecordingRequest.value) showRecoveryPrompt(candidate, matchingCheckpoint)
    }

    private suspend fun resolveIncompleteWorkoutForRecovery(
        context: Context,
        profile: String,
        store: WorkoutRecoveryCheckpointStore,
        checkpoint: WorkoutRecoveryCheckpoint?
    ): IncompleteWorkout? {
        val db = AppDatabase.getDatabase(context, profile)
        val records = db.workoutRecordDao().getAll()
        val now = System.currentTimeMillis()
        val cutoff = now - RECOVERY_PROMPT_WINDOW_MS
        val candidates = records.sortedWith(
            compareByDescending<com.gabstra.myworkoutassistant.shared.WorkoutRecord> {
                it.workoutHistoryId == checkpoint?.workoutHistoryId && it.workoutId == checkpoint.workoutId
            }.thenByDescending { it.lastActiveSyncAt }.thenByDescending { it.activeSessionRevision }
        )
        candidates.forEach { record ->
            val workoutHistory = db.workoutHistoryDao().getWorkoutHistoryById(record.workoutHistoryId)
            if (workoutHistory == null || workoutHistory.isDone ||
                workoutHistory.origin == WorkoutHistoryOrigin.USER_IMPORTED
            ) {
                db.workoutRecordDao().deleteById(record.id)
                return@forEach
            }
            if (workoutHistory.workoutId != record.workoutId ||
                record.ownerDevice != SessionOwnerDevice.WEAR.name ||
                record.lastKnownSessionState == WATCH_SESSION_STATE_RETURNED_HOME ||
                store.isDismissed(profile, record.workoutHistoryId)
            ) return@forEach

            // An old session remains resumable from details; only automatic prompting expires.
            val lastActivity = listOfNotNull(
                record.lastActiveSyncAt?.let(::toEpochMillis),
                workoutHistory.knownStartTimeOrNull()?.let(::toEpochMillis),
                checkpoint?.takeIf {
                    it.workoutHistoryId == record.workoutHistoryId && it.workoutId == record.workoutId
                }?.updatedAtEpochMs
            ).maxOrNull() ?: return@forEach
            if (lastActivity !in cutoff..now) return@forEach

            val workout = workoutStore.workouts.firstOrNull { candidate ->
                candidate.id == record.workoutId
            } ?: return@forEach

            return IncompleteWorkout(
                workoutHistory = workoutHistory,
                workoutName = workout.name,
                workoutId = workout.id
            )
        }

        return null
    }

    private fun shouldShowTimerOptions(
        checkpoint: WorkoutRecoveryCheckpoint?,
        workoutId: UUID
    ): Boolean {
        if (checkpoint == null || checkpoint.workoutId != workoutId) return false
        val timerEligibleState =
            checkpoint.stateType == RecoveryStateType.SET || checkpoint.stateType == RecoveryStateType.REST
        if (!timerEligibleState) return false
        if (checkpoint.isCalibrationSetExecution) return false

        val targetExercise = findExerciseForCheckpoint(checkpoint, workoutId) ?: return false
        val targetSet = checkpoint.setId?.let { setId ->
            targetExercise.sets.firstOrNull { it.id == setId }
        } ?: checkpoint.setIndex?.toInt()?.let { setIndex ->
            targetExercise.sets.getOrNull(setIndex)
        } ?: return false

        return targetSet is TimedDurationSet || targetSet is EnduranceSet || targetSet is RestSet
    }

    private fun resolveRecoveryExerciseName(
        incompleteWorkout: IncompleteWorkout,
        checkpoint: WorkoutRecoveryCheckpoint?
    ): String? {
        return checkpoint
            ?.takeIf { it.workoutId == incompleteWorkout.workoutId }
            ?.let { findExerciseForCheckpoint(it, incompleteWorkout.workoutId)?.name }
    }

    private fun findExerciseForCheckpoint(
        checkpoint: WorkoutRecoveryCheckpoint,
        workoutId: UUID
    ): Exercise? {
        val workout = workoutStore.workouts.firstOrNull { it.id == workoutId } ?: return null
        val exercises = workout.workoutComponents.filterIsInstance<Exercise>() +
            workout.workoutComponents.filterIsInstance<Superset>().flatMap { it.exercises }

        return checkpoint.exerciseId?.let { exerciseId ->
            exercises.firstOrNull { it.id == exerciseId }
        } ?: exercises.firstOrNull()
    }

    fun persistRecoverySnapshotNow(synchronous: Boolean = false): Boolean {
        forceSyncRecoveryWrite = synchronous
        lastSynchronousRecoveryWriteSucceeded = !synchronous
        try {
            rebuildScreenState()
            return !synchronous || lastSynchronousRecoveryWriteSucceeded
        } finally {
            forceSyncRecoveryWrite = false
        }
    }

    suspend fun persistWorkoutRecordNow(
        exerciseId: UUID,
        setIndex: UInt,
        lastKnownSessionStateOverride: String? = null
    ): WorkoutRecord? = upsertWorkoutRecordNow(
        exerciseId = exerciseId,
        setIndex = setIndex,
        lastKnownSessionStateOverride = lastKnownSessionStateOverride
    )

    fun clearWorkoutInProgressFlag() {
        val context = applicationContext ?: return
        val prefs = context.getSharedPreferences("workout_state", Context.MODE_PRIVATE)
        prefs.edit { putBoolean("isWorkoutInProgress", false) }
    }

    override suspend fun onSessionRehydrationRejected(blocker: WorkoutStartBlocker?) {
        clearWorkoutInProgressFlag()
        _showRecoveredWorkoutNotice.value = false
        _sessionRehydrateRejectedEvent.value += 1
    }

    /**
     * Discards an incomplete workout: deletes the workout record and persisted history row
     * locally, then notifies mobile to mirror the deletion.
     */
    fun discardIncompleteWorkout(incompleteWorkout: IncompleteWorkout): Job {
        return launchIO {
            runWearDiscardOperation {
                discardIncompleteWorkoutAndApplyState(
                    WearDiscardTarget(
                        workoutId = incompleteWorkout.workoutId,
                        workoutHistoryId = incompleteWorkout.workoutHistory.id,
                        source = WearDiscardTargetSource.CurrentHistory
                    )
                )
            }
        }
    }

    fun discardCurrentIncompleteWorkout(): Job? {
        val selectedWorkoutId = selectedWorkout.value.id
        return launchIO {
            runWearDiscardOperation {
                val checkpoint = getSavedRecoveryCheckpoint()
                val persistedRecord = runCatching {
                    workoutRecordDao.getWorkoutRecordByWorkoutId(selectedWorkoutId)
                }.getOrElse { exception ->
                    Log.e(
                        WORKOUT_SYNC_LOG_TAG,
                        "Failed reading workout record while resolving discard target " +
                            "workoutId=$selectedWorkoutId",
                        exception
                    )
                    null
                }
                val target = resolveWearDiscardTarget(
                    selectedWorkoutId = selectedWorkoutId,
                    currentWorkoutHistory = currentWorkoutHistory,
                    workoutRecord = _workoutRecord,
                    persistedRecord = persistedRecord,
                    checkpoint = checkpoint
                )
                if (target == null) {
                    Log.e(
                        WORKOUT_SYNC_LOG_TAG,
                        "Discard aborted: no workout record, history, or recovery checkpoint " +
                            "matched selected workoutId=$selectedWorkoutId"
                    )
                    failWearDiscard("No incomplete workout matched the selected workout")
                }
                Log.d(
                    WORKOUT_SYNC_LOG_TAG,
                    "Discard current incomplete workout workoutId=${target.workoutId} " +
                        "historyId=${target.workoutHistoryId} source=${target.source}"
                )
                discardIncompleteWorkoutAndApplyState(target)
            }
        }
    }

    private suspend fun runWearDiscardOperation(block: suspend () -> Unit) {
        try {
            block()
        } catch (cancellation: CancellationException) {
            throw cancellation
        } catch (exception: Exception) {
            Log.e(WORKOUT_SYNC_LOG_TAG, "Workout discard failed", exception)
            throw CancellationException("Workout discard failed: ${exception.message}")
        }
    }

    private fun failWearDiscard(reason: String): Nothing {
        throw CancellationException(reason)
    }

    private suspend fun discardIncompleteWorkoutAndApplyState(target: WearDiscardTarget) {
        val context = applicationContext
        if (context == null) {
            Log.e(WORKOUT_SYNC_LOG_TAG, "Discard aborted: application context unavailable")
            failWearDiscard("Application context unavailable")
        }
        cancelPendingWorkoutHistorySyncForDiscardedHistory(context, target.workoutHistoryId)
        val deleted = deleteIncompleteWorkoutLocally(target)
        if (!deleted) {
            failWearDiscard(
                "Local deletion failed for workoutHistoryId=${target.workoutHistoryId}"
            )
        }
        stopWorkoutSessionHeartbeat()
        withContext(NonCancellable + Dispatchers.Main) {
            if (currentWorkoutHistory?.id == target.workoutHistoryId) {
                currentWorkoutHistory = null
            }
            if (_workoutRecord?.workoutHistoryId == target.workoutHistoryId) {
                _workoutRecord = null
            }
            if (pendingResumeWorkoutHistoryId == target.workoutHistoryId) {
                pendingResumeWorkoutHistoryId = null
            }
            if (shouldClearRecoveryCheckpointForDiscardedWorkout(getSavedRecoveryCheckpoint(), target)) {
                clearRecoveryCheckpoint()
            }
            clearWorkoutInProgressFlag()
            refreshSelectedWorkoutRecord()
            // The local delete is the user-visible action: close the recovery prompt now so a
            // slow or wedged phone link can never hold the dialog open.
            hideRecoveryPrompt()
        }
        // The phone notification is best-effort bookkeeping, never a reason to hold the
        // discard job (and the UI joined on it) while handshake retries and completion
        // waits run against an unresponsive phone.
        launchIO {
            sendDiscardIncompleteWorkoutToPhone(
                workoutId = target.workoutId,
                workoutHistoryId = target.workoutHistoryId
            )
        }
    }

    private suspend fun deleteIncompleteWorkoutLocally(target: WearDiscardTarget): Boolean {
        val workoutId = target.workoutId
        val workoutHistoryId = target.workoutHistoryId
        Log.d(
            WORKOUT_SYNC_LOG_TAG,
            "Discard local+sync start workoutId=$workoutId workoutHistoryId=$workoutHistoryId"
        )
        return withContext(NonCancellable) {
            runCatching {
                val historyBeforeDelete = workoutHistoryDao.getWorkoutHistoryById(workoutHistoryId)
                val recordBeforeDelete =
                    workoutRecordDao.getWorkoutRecordByWorkoutHistoryId(workoutHistoryId)
                if (historyBeforeDelete == null && recordBeforeDelete == null) {
                    Log.w(
                        WORKOUT_SYNC_LOG_TAG,
                        "Discard target no longer exists workoutId=$workoutId " +
                            "workoutHistoryId=$workoutHistoryId"
                    )
                    return@runCatching false
                }

                setHistoryDao.deleteByWorkoutHistoryId(workoutHistoryId)
                restHistoryDao.deleteByWorkoutHistoryId(workoutHistoryId)
                exerciseSessionProgressionDao.deleteByWorkoutHistoryId(workoutHistoryId)
                workoutRecordDao.deleteByWorkoutHistoryId(workoutHistoryId)
                workoutHistoryDao.deleteById(workoutHistoryId)

                val historyStillPresent = workoutHistoryDao.getWorkoutHistoryById(workoutHistoryId) != null
                val recordStillPresent =
                    workoutRecordDao.getWorkoutRecordByWorkoutHistoryId(workoutHistoryId) != null
                if (historyStillPresent || recordStillPresent) {
                    Log.e(
                        WORKOUT_SYNC_LOG_TAG,
                        "Discard local delete verification failed workoutId=$workoutId " +
                            "workoutHistoryId=$workoutHistoryId historyPresent=$historyStillPresent " +
                            "recordPresent=$recordStillPresent"
                    )
                    false
                } else {
                    Log.d(
                        WORKOUT_SYNC_LOG_TAG,
                        "Discard local delete complete workoutId=$workoutId " +
                            "workoutHistoryId=$workoutHistoryId"
                    )
                    true
                }
            }.getOrElse { exception ->
                Log.e(
                    WORKOUT_SYNC_LOG_TAG,
                    "Discard local delete failed workoutId=$workoutId workoutHistoryId=$workoutHistoryId",
                    exception
                )
                false
            }
        }
    }

    /**
     * Removes the discarded history from every outbound-sync path that could otherwise re-upload
     * it after the local delete. Other pending sessions keep their queue entries and are retried.
     */
    private suspend fun cancelPendingWorkoutHistorySyncForDiscardedHistory(
        context: Context,
        workoutHistoryId: UUID
    ) {
        withContext(NonCancellable + Dispatchers.Main) {
            dequeuePendingWorkoutHistoryId(context, workoutHistoryId)
            pendingSyncTransactions.entries.removeAll { it.value.id == workoutHistoryId }
            syncDebouncer.cancel()

            val remainingPendingIds = getPendingWorkoutHistoryIds(context)
            val decisions = mutableListOf<WearWorkoutHistorySyncDecision>()
            val activeClaim = activeDirectSyncClaim
            when {
                activeClaim == null -> Unit
                activeClaim.claimedHistoryIds.isEmpty() -> {
                    // An empty claim sends the currently selected session, which is the discard target.
                    WearOutboundWorkoutHistorySyncCoordinator.cancelInFlightIntermediateSync()
                    activeDirectSyncJob?.cancel()
                    resetActiveDirectSyncState()
                    decisions += WearOutboundWorkoutHistorySyncCoordinator.completeDirectSend(
                        claim = activeClaim,
                        success = true,
                        pendingHistoryIds = remainingPendingIds
                    )
                }
                workoutHistoryId in activeClaim.claimedHistoryIds -> {
                    activeDirectSyncJob?.cancel()
                    resetActiveDirectSyncState()
                    decisions += WearOutboundWorkoutHistorySyncCoordinator.completeDirectSend(
                        claim = activeClaim,
                        success = true,
                        pendingHistoryIds = remainingPendingIds
                    )
                }
            }

            // Drop a debounced intermediate claim prepared for the discarded current session.
            val queuedIntermediate =
                WearOutboundWorkoutHistorySyncCoordinator.consumeDebouncedIntermediateSync()
            if (queuedIntermediate is WearWorkoutHistorySyncDecision.StartDirect) {
                WearOutboundWorkoutHistorySyncCoordinator.cancelInFlightIntermediateSync()
            }

            // Purge any queued or worker-reserved bookkeeping for this exact history id.
            decisions += WearOutboundWorkoutHistorySyncCoordinator.completeDirectSend(
                claim = WearDirectHistorySyncClaim(
                    reason = WearWorkoutHistorySyncReason.CompletedWorkout,
                    claimedHistoryIds = setOf(workoutHistoryId)
                ),
                success = true,
                pendingHistoryIds = remainingPendingIds
            )

            _hasPendingWorkoutSync.value =
                WearOutboundWorkoutHistorySyncCoordinator.hasPendingSyncWork()
            if (remainingPendingIds.isNotEmpty()) {
                WorkoutHistorySyncWorker.enqueue(context)
            }
            decisions.forEach { decision ->
                handleWearWorkoutHistorySyncDecision(decision, context)
            }
            Log.d(
                WORKOUT_SYNC_LOG_TAG,
                "Discard pending sync cancel complete workoutHistoryId=$workoutHistoryId " +
                    "remainingPendingHistoryCount=${remainingPendingIds.size}"
            )
        }
    }

    private fun resetActiveDirectSyncState() {
        activeDirectSyncJob = null
        activeDirectSyncClaim = null
        _isSyncingToPhone.value = false
        if (_syncStatus.value == SyncStatus.Syncing) {
            _syncStatus.value = SyncStatus.Idle
        }
        cancelSyncTimeouts()
    }

    private suspend fun sendDiscardIncompleteWorkoutToPhone(
        workoutId: UUID,
        workoutHistoryId: UUID
    ) {
        val client = dataClient ?: run {
            Log.w("WorkoutSync", "Discard sync skipped: dataClient not initialized")
            return
        }
        val context = applicationContext
        val transactionId = UUID.randomUUID().toString()
        val path = DataLayerPaths.buildPath(DataLayerPaths.WORKOUT_HISTORY_DISCARD_PREFIX, transactionId)
        val request = PutDataMapRequest.create(path).apply {
            dataMap.putString("transactionId", transactionId)
            dataMap.putString("workoutId", workoutId.toString())
            dataMap.putString("workoutHistoryId", workoutHistoryId.toString())
            dataMap.putString("timestamp", System.currentTimeMillis().toString())
            context?.let { dataMap.putString(PROFILE_ID_KEY, Profiles.activeProfileId(it)) }
        }.asPutDataRequest().setUrgent()
        val completionWaiter = SyncHandshakeManager.registerCompletionWaiter(transactionId)
        val errorWaiter = SyncHandshakeManager.registerErrorWaiter(transactionId)

        try {
            if (context != null) {
                val connected = checkConnection(context)
                if (!connected) {
                    Log.e(
                        "WorkoutSync",
                        "Discard sync aborted: no connected phone node tx=$transactionId workoutId=$workoutId workoutHistoryId=$workoutHistoryId"
                    )
                    return
                }

                val handshakeOk = sendSyncRequest(
                    dataClient = client,
                    transactionId = transactionId,
                    context = context
                )
                if (!handshakeOk) {
                    Log.w(
                        "WorkoutSync",
                        "Discard sync proceeding without ACK after handshake timeout tx=$transactionId workoutId=$workoutId workoutHistoryId=$workoutHistoryId"
                    )
                }
            }

            Log.d(
                "WorkoutSync",
                "Sending workout discard event tx=$transactionId workoutId=$workoutId workoutHistoryId=$workoutHistoryId"
            )
            val putCompleted = awaitDataLayerTaskWithTimeout(10_000L) {
                Tasks.await(client.putDataItem(request))
            } != null
            if (!putCompleted) {
                Log.e(
                    "WorkoutSync",
                    "Discard event put stalled tx=$transactionId workoutId=$workoutId workoutHistoryId=$workoutHistoryId"
                )
            }
            delay(100)
            Log.d(
                "WorkoutSync",
                "Sent workout discard event tx=$transactionId workoutId=$workoutId workoutHistoryId=$workoutHistoryId"
            )
            val completionTimeout = DataLayerListenerService.calculateCompletionTimeout(1)
            val result = withTimeoutOrNull(completionTimeout) {
                select<Pair<Boolean, String?>> {
                    completionWaiter.onAwait {
                        Pair(true, null)
                    }
                    errorWaiter.onAwait { errorMessage ->
                        Pair(false, errorMessage)
                    }
                }
            }

            when {
                result == null -> {
                    Log.e(
                        "WorkoutSync",
                        "Discard sync completion timeout tx=$transactionId workoutId=$workoutId workoutHistoryId=$workoutHistoryId timeoutMs=$completionTimeout"
                    )
                }
                result.first -> {
                    Log.d(
                        "WorkoutSync",
                        "Discard sync completed tx=$transactionId workoutId=$workoutId workoutHistoryId=$workoutHistoryId"
                    )
                }
                else -> {
                    Log.e(
                        "WorkoutSync",
                        "Discard sync failed tx=$transactionId workoutId=$workoutId workoutHistoryId=$workoutHistoryId error=${result.second}"
                    )
                }
            }
        } catch (exception: Exception) {
            Log.e(
                "WorkoutSync",
                "Failed to send workout discard event tx=$transactionId workoutId=$workoutId workoutHistoryId=$workoutHistoryId",
                exception
            )
        } finally {
            SyncHandshakeManager.cleanup(transactionId)
        }
    }

    private val _hrDisplayMode = mutableIntStateOf(0)
    val hrDisplayMode: State<Int> = _hrDisplayMode.asIntState()
    private val _headerDisplayMode = mutableIntStateOf(0)
    val headerDisplayMode: State<Int> = _headerDisplayMode.asIntState()
    private val _isRestTimerPageVisible = mutableStateOf(true)
    val isRestTimerPageVisible: State<Boolean> = _isRestTimerPageVisible
    private val _isExerciseDetailPageVisible = mutableStateOf(true)
    val isExerciseDetailPageVisible: State<Boolean> = _isExerciseDetailPageVisible
    private val _isExerciseTimerPageVisible = mutableStateOf(true)
    val isExerciseTimerPageVisible: State<Boolean> = _isExerciseTimerPageVisible

    fun setExerciseTimerPageVisibility(isVisible: Boolean) {
        _isExerciseTimerPageVisible.value = isVisible
    }

    private val _isSyncingToPhone = mutableStateOf(false)
    val isSyncingToPhone: State<Boolean> = _isSyncingToPhone

    enum class SyncStatus {
        Idle,
        Syncing,
        Success,
        Failure
    }

    private val _syncStatus = MutableStateFlow(SyncStatus.Idle)
    val syncStatus: StateFlow<SyncStatus> = _syncStatus.asStateFlow()

    private val _hasPendingWorkoutSync = mutableStateOf(false)
    val hasPendingWorkoutSync: State<Boolean> = _hasPendingWorkoutSync
    
    // Timeout jobs for sync state cleanup
    private var isSyncingToPhoneTimeoutJob: Job? = null
    private var syncStatusTimeoutJob: Job? = null
    
    /**
     * Starts a timeout coroutine that resets _isSyncingToPhone after 10 seconds if still syncing.
     */
    private fun startIsSyncingToPhoneTimeout() {
        isSyncingToPhoneTimeoutJob?.cancel()
        isSyncingToPhoneTimeoutJob = launchDefault {
            delay(SYNC_TIMEOUT_MS)
            if (_isSyncingToPhone.value) {
                _isSyncingToPhone.value = false
                Log.w(TAG, "Sync timeout: resetting _isSyncingToPhone after $SYNC_TIMEOUT_MS ms")
            }
        }
    }
    
    /**
     * Starts a timeout coroutine that resets _syncStatus after 10 seconds if still syncing.
     */
    private fun startSyncStatusTimeout() {
        syncStatusTimeoutJob?.cancel()
        syncStatusTimeoutJob = launchDefault {
            delay(SYNC_TIMEOUT_MS)
            if (_syncStatus.value == SyncStatus.Syncing) {
                _syncStatus.value = SyncStatus.Idle
                Log.w(TAG, "Sync timeout: resetting _syncStatus after $SYNC_TIMEOUT_MS ms")
            }
        }
    }
    
    /**
     * Cancels timeout jobs when sync completes.
     */
    private fun cancelSyncTimeouts() {
        isSyncingToPhoneTimeoutJob?.cancel()
        isSyncingToPhoneTimeoutJob = null
        syncStatusTimeoutJob?.cancel()
        syncStatusTimeoutJob = null
    }

    fun switchHrDisplayMode() {
        _hrDisplayMode.intValue = (_hrDisplayMode.intValue + 1) % 3
        rebuildScreenState()
    }

    fun switchHeaderDisplayMode() {
        _headerDisplayMode.intValue = (_headerDisplayMode.intValue + 1) % 2
        rebuildScreenState()
    }

    fun setRestTimerPageVisibility(isVisible: Boolean) {
        if (_isRestTimerPageVisible.value == isVisible) return
        _isRestTimerPageVisible.value = isVisible
        rebuildScreenState()
    }

    fun setExerciseDetailPageVisibility(isVisible: Boolean) {
        if (_isExerciseDetailPageVisible.value == isVisible) return
        _isExerciseDetailPageVisible.value = isVisible
        rebuildScreenState()
    }

    fun onPhoneConnectionChanged(isConnected: Boolean) {
        if (!isConnected) return
        handleWearWorkoutHistorySyncDecision(
            WearOutboundWorkoutHistorySyncCoordinator.notifyPhoneReconnect(
                pendingHistoryIds = applicationContext?.let(::getPendingWorkoutHistoryIds) ?: emptySet()
            ),
            resolveSyncContext(null)
        )
    }

    override fun rebuildScreenState() {
        refreshEnableDimmingState()
        val newState = WorkoutScreenState(
            workoutState = workoutState.value,
            sessionPhase = sessionPhase.value,
            nextWorkoutState = nextWorkoutState.value,
            selectedWorkout = selectedWorkout.value,
            isPaused = isPaused.value,
            hasWorkoutRecord = hasWorkoutRecord.value,
            isRefreshing = isRefreshing.value,
            isCustomDialogOpen = isCustomDialogOpen.value,
            enableWorkoutNotificationFlow = enableWorkoutNotificationFlow.value,
            userAge = userAge.value,
            measuredMaxHeartRate = workoutStore.measuredMaxHeartRate,
            restingHeartRate = workoutStore.restingHeartRate,
            userFemale = workoutStore.sex,
            userVo2MaxMlKgMin = workoutStore.estimatedVo2MaxMlKgMin,
            startWorkoutTime = startWorkoutTime,
            enableDimming = enableDimming.value,
            keepScreenOn = keepScreenOn.value,
            isAlertSoundEnabled = alertSoundEnabled.value,
            currentScreenDimmingState = currentScreenDimmingState.value,
            headerDisplayMode = _headerDisplayMode.intValue,
            hrDisplayMode = _hrDisplayMode.intValue,
            isRestTimerPageVisible = isRestTimerPageVisible.value,
            isExerciseDetailPageVisible = isExerciseDetailPageVisible.value,
        )
        
        // Only emit if state actually changed
        if (_screenState.value != newState) {
            _screenState.value = newState
        }

        updateWorkoutSessionHeartbeat(newState)
        persistRecoveryCheckpointForCurrentState(newState)
        motionCaptureCoordinator?.onScreenStateChanged(newState)
    }

    private fun updateWorkoutSessionHeartbeat(screenState: WorkoutScreenState) {
        val shouldRun = screenState.sessionPhase == com.gabstra.myworkoutassistant.shared.workout.ui.WorkoutSessionPhase.ACTIVE &&
            screenState.workoutState !is WorkoutState.Completed &&
            dataClient != null

        if (shouldRun) {
            startWorkoutSessionHeartbeat()
        } else {
            stopWorkoutSessionHeartbeat()
        }
    }

    private fun startWorkoutSessionHeartbeat() {
        if (workoutSessionHeartbeatJob?.isActive == true) return
        workoutSessionHeartbeatJob = launchIO {
            while (true) {
                val heartbeat = withContext(Dispatchers.Main) {
                    buildWorkoutSessionHeartbeatSnapshot()
                }
                if (heartbeat == null) {
                    stopWorkoutSessionHeartbeat()
                    return@launchIO
                }
                sendWorkoutSessionHeartbeat(heartbeat)
                delay(DEFAULT_WORKOUT_SESSION_HEARTBEAT_INTERVAL_MS)
            }
        }
    }

    private fun sendImmediateWorkoutSessionHeartbeatIfPossible() {
        launchIO {
            val heartbeat = withContext(Dispatchers.Main) {
                buildWorkoutSessionHeartbeatSnapshot()
            } ?: return@launchIO
            sendWorkoutSessionHeartbeat(heartbeat)
        }
    }

    fun stopWorkoutSessionHeartbeat() {
        workoutSessionHeartbeatJob?.cancel()
        workoutSessionHeartbeatJob = null
    }

    private fun buildWorkoutSessionHeartbeatSnapshot(): WorkoutSessionHeartbeat? {
        val record = _workoutRecord ?: return null
        val history = currentWorkoutHistory ?: return null
        if (history.isDone || record.ownerDevice != SessionOwnerDevice.WEAR.name) return null
        if (record.lastKnownSessionState == WATCH_SESSION_STATE_RETURNED_HOME) return null

        val currentState = workoutState.value
        val (exerciseId, setIndex, sessionState) = when (currentState) {
            is WorkoutState.Set -> Triple(
                currentState.exerciseId,
                currentState.setIndex,
                currentState::class.simpleName ?: "Set"
            )
            is WorkoutState.CalibrationLoadSelection -> Triple(
                currentState.exerciseId,
                currentState.setIndex,
                currentState::class.simpleName ?: "CalibrationLoadSelection"
            )
            is WorkoutState.CalibrationRIRSelection -> Triple(
                currentState.exerciseId,
                currentState.setIndex,
                currentState::class.simpleName ?: "CalibrationRIRSelection"
            )
            is WorkoutState.AutoRegulationRIRSelection -> Triple(
                currentState.exerciseId,
                currentState.setIndex,
                currentState::class.simpleName ?: "AutoRegulationRIRSelection"
            )
            is WorkoutState.Rest -> Triple(
                currentState.exerciseId ?: record.exerciseId,
                record.setIndex,
                currentState::class.simpleName ?: "Rest"
            )
            else -> Triple(
                record.exerciseId,
                record.setIndex,
                currentState::class.simpleName ?: "Active"
            )
        }

        return WorkoutSessionHeartbeat(
            workoutId = record.workoutId,
            workoutHistoryId = history.id,
            exerciseId = exerciseId,
            setIndex = setIndex,
            sessionState = sessionState,
            activeSessionRevision = record.activeSessionRevision,
            sentAtEpochMs = System.currentTimeMillis(),
            motionCaptureEnabled = motionCaptureCoordinator?.uiState?.value?.collectionEnabled,
        )
    }

    private suspend fun sendWorkoutSessionHeartbeat(heartbeat: WorkoutSessionHeartbeat) {
        val client = dataClient ?: return
        val request = PutDataMapRequest.create(DataLayerPaths.WORKOUT_SESSION_HEARTBEAT_PATH).apply {
            // Which profile is training, so the phone updates that profile's session record.
            applicationContext?.let {
                dataMap.putString(PROFILE_ID_KEY, Profiles.activeProfileId(it))
            }
            dataMap.putString(WorkoutSessionHeartbeatKeys.WORKOUT_ID, heartbeat.workoutId.toString())
            dataMap.putString(
                WorkoutSessionHeartbeatKeys.WORKOUT_HISTORY_ID,
                heartbeat.workoutHistoryId.toString()
            )
            dataMap.putString(WorkoutSessionHeartbeatKeys.EXERCISE_ID, heartbeat.exerciseId.toString())
            dataMap.putLong(WorkoutSessionHeartbeatKeys.SET_INDEX, heartbeat.setIndex.toLong())
            dataMap.putString(WorkoutSessionHeartbeatKeys.SESSION_STATE, heartbeat.sessionState)
            dataMap.putLong(
                WorkoutSessionHeartbeatKeys.ACTIVE_SESSION_REVISION,
                heartbeat.activeSessionRevision.toLong()
            )
            dataMap.putLong(WorkoutSessionHeartbeatKeys.SENT_AT_EPOCH_MS, heartbeat.sentAtEpochMs)
            heartbeat.motionCaptureEnabled?.let { enabled ->
                dataMap.putBoolean(WorkoutSessionHeartbeatKeys.MOTION_CAPTURE_ENABLED, enabled)
            }
        }.asPutDataRequest().setUrgent()

        runCatching {
            Tasks.await(client.putDataItem(request))
            Log.d(
                "WorkoutSessionHeartbeat",
                "Sent heartbeat workoutId=${heartbeat.workoutId} historyId=${heartbeat.workoutHistoryId} " +
                    "revision=${heartbeat.activeSessionRevision} state=${heartbeat.sessionState}"
            )
        }.onFailure { exception ->
            Log.w(
                "WorkoutSessionHeartbeat",
                "Failed to send heartbeat workoutId=${heartbeat.workoutId} historyId=${heartbeat.workoutHistoryId}",
                exception
            )
        }
    }

    private fun persistRecoveryCheckpointForCurrentState(screenState: WorkoutScreenState) {
        val context = applicationContext ?: return
        val selectedWorkoutId = selectedWorkout.value.id

        // Clear checkpoint only when workout is completed. Use synchronous write so the clear
        // is durable before process death (e.g. user leaves immediately after completion).
        if (screenState.workoutState is WorkoutState.Completed) {
            checkpointStore()?.clear(synchronous = true)
            lastCheckpointFingerprint = null
            clearRuntimeSnapshotPersistenceTracking()
            return
        }

        // A dismissed or deliberately left workout is inactive but still manually resumable.
        // Only completion, discard or starting a new session owns checkpoint removal.
        if (screenState.sessionPhase != WorkoutSessionPhase.ACTIVE) return

        val currentState = screenState.workoutState
        val stateType = when (currentState) {
            is WorkoutState.Set -> RecoveryStateType.SET
            is WorkoutState.Rest -> RecoveryStateType.REST
            is WorkoutState.CalibrationLoadSelection -> RecoveryStateType.CALIBRATION_LOAD
            is WorkoutState.CalibrationRIRSelection -> RecoveryStateType.CALIBRATION_RIR
            is WorkoutState.AutoRegulationRIRSelection -> RecoveryStateType.AUTO_REGULATION_RIR
            else -> RecoveryStateType.UNKNOWN
        }

        if (stateType == RecoveryStateType.UNKNOWN) {
            return
        }

        val exerciseId = when (currentState) {
            is WorkoutState.Set -> currentState.exerciseId
            is WorkoutState.Rest -> currentState.exerciseId
            is WorkoutState.CalibrationLoadSelection -> currentState.exerciseId
            is WorkoutState.CalibrationRIRSelection -> currentState.exerciseId
            is WorkoutState.AutoRegulationRIRSelection -> currentState.exerciseId
            else -> null
        }

        val setId = when (currentState) {
            is WorkoutState.Set -> currentState.set.id
            is WorkoutState.Rest -> currentState.set.id
            is WorkoutState.CalibrationLoadSelection -> currentState.calibrationSet.id
            is WorkoutState.CalibrationRIRSelection -> currentState.calibrationSet.id
            is WorkoutState.AutoRegulationRIRSelection -> currentState.workSet.id
            else -> null
        }

        val setIndex = when (currentState) {
            is WorkoutState.Set -> currentState.setIndex
            is WorkoutState.CalibrationLoadSelection -> currentState.setIndex
            is WorkoutState.CalibrationRIRSelection -> currentState.setIndex
            is WorkoutState.AutoRegulationRIRSelection -> currentState.setIndex
            else -> null
        }

        val restOrder = (currentState as? WorkoutState.Rest)?.order
        var setStartEpochMs = (currentState as? WorkoutState.Set)?.startTime?.let(::toEpochMillis)
        if (stateType == RecoveryStateType.SET && setStartEpochMs == null) {
            val existingCheckpoint = checkpointStore()?.load()
            if (
                existingCheckpoint?.workoutId == selectedWorkoutId &&
                existingCheckpoint.stateType == RecoveryStateType.SET &&
                existingCheckpoint.exerciseId == exerciseId &&
                existingCheckpoint.setId == setId &&
                existingCheckpoint.setStartEpochMs != null
            ) {
                setStartEpochMs = existingCheckpoint.setStartEpochMs
            }
        }

        val timerProgress = getTimerProgressKey(currentState)
        // The state-machine export is cheap, but encoding the full runtime snapshot is not.
        // Resolve the sequence index first so an unchanged fingerprint can return without encoding.
        val stateMachineSnapshot = exportRecoveryStateMachine()
        val sequenceIndex = stateMachineSnapshot?.second ?: -1
        val fingerprintBase =
            "$selectedWorkoutId:$stateType:$exerciseId:$setId:$setIndex:$restOrder:$setStartEpochMs:$sequenceIndex"
        val fingerprint = "$fingerprintBase:$timerProgress"

        if (fingerprint == lastCheckpointFingerprint) {
            if (forceSyncRecoveryWrite) {
                val store = WorkoutRecoveryCheckpointStore(context)
                val checkpointSaved = store.save(
                    checkpoint = WorkoutRecoveryCheckpoint(
                        workoutId = selectedWorkoutId,
                        workoutHistoryId = currentWorkoutHistory?.id,
                        stateType = stateType,
                        isCalibrationSetExecution =
                            (currentState as? WorkoutState.Set)?.isCalibrationSet == true,
                        exerciseId = exerciseId,
                        setId = setId,
                        setIndex = setIndex,
                        restOrder = restOrder,
                        setStartEpochMs = setStartEpochMs,
                        updatedAtEpochMs = System.currentTimeMillis()
                    ),
                    synchronous = true
                )
                val snapshotSaved = store.loadRuntimeSnapshotJson()?.let {
                    store.saveRuntimeSnapshotJson(it, synchronous = true)
                } ?: true
                lastSynchronousRecoveryWriteSucceeded = checkpointSaved && snapshotSaved
            }
            return
        }

        val nowMs = System.currentTimeMillis()
        val checkpoint = WorkoutRecoveryCheckpoint(
            workoutId = selectedWorkoutId,
            workoutHistoryId = currentWorkoutHistory?.id,
            stateType = stateType,
            isCalibrationSetExecution = (currentState as? WorkoutState.Set)?.isCalibrationSet == true,
            exerciseId = exerciseId,
            setId = setId,
            setIndex = setIndex,
            restOrder = restOrder,
            setStartEpochMs = setStartEpochMs,
            updatedAtEpochMs = nowMs
        )

        val checkpointStore = WorkoutRecoveryCheckpointStore(context)
        val isTimerOnlyChange = lastRuntimeSnapshotFingerprintBase == fingerprintBase &&
            lastRuntimeSnapshotPersistedAtMs > 0L &&
            nowMs - lastRuntimeSnapshotPersistedAtMs < RUNTIME_SNAPSHOT_TIMER_DEBOUNCE_MS
        if (!forceSyncRecoveryWrite && isTimerOnlyChange) {
            checkpointStore.saveTimerTick(checkpoint)
            lastCheckpointFingerprint = fingerprint
            return
        }

        // Save the fallback before encoding, even when a snapshot cannot be produced.
        val checkpointSaved = checkpointStore.save(checkpoint, synchronous = forceSyncRecoveryWrite)
        lastCheckpointFingerprint = fingerprint
        stateMachineSnapshot?.let { (sequence, currentIndex) ->
            val runtimeSnapshotJson = WorkoutRecoverySnapshotCodec.encode(
                workoutId = selectedWorkoutId,
                workoutHistoryId = currentWorkoutHistory?.id,
                currentIndex = currentIndex,
                sequenceItems = sequence,
                rotationOrders = cadenceRotationOrdersSnapshot()
            )
            val snapshotSaved = checkpointStore.saveRuntimeSnapshotJson(
                snapshotJson = runtimeSnapshotJson,
                synchronous = forceSyncRecoveryWrite
            )
            lastRuntimeSnapshotFingerprintBase = fingerprintBase
            lastRuntimeSnapshotPersistedAtMs = nowMs
            if (forceSyncRecoveryWrite) lastSynchronousRecoveryWriteSucceeded =
                checkpointSaved && snapshotSaved
        } ?: run {
            if (forceSyncRecoveryWrite) {
                // The checkpoint itself is the durable resume fallback when snapshot encoding
                // cannot produce a state-machine snapshot.
                lastSynchronousRecoveryWriteSucceeded = checkpointSaved
            }
        }
    }

    private fun clearRuntimeSnapshotPersistenceTracking() {
        lastRuntimeSnapshotFingerprintBase = null
        lastRuntimeSnapshotPersistedAtMs = 0L
    }

    private fun getTimerProgressKey(state: WorkoutState): Int {
        return when (state) {
            is WorkoutState.Set -> when (val setData = state.currentSetData) {
                is TimedDurationSetData -> setData.endTimer
                is EnduranceSetData -> setData.endTimer
                else -> -1
            }
            is WorkoutState.Rest -> {
                (state.currentSetData as? RestSetData)?.endTimer ?: -1
            }
            else -> -1
        }
    }

    fun sendAll(context: Context) {
        launchMain {
            try {
                withContext(Dispatchers.IO) {
                    val statuses = mutableListOf<Boolean>()
                    val workouts = workoutStore.workouts.filter { it.enabled && it.isActive }

                    if (workouts.isEmpty()) return@withContext

                    workouts.forEach {
                        try {
                            // Sessions are recorded against the workout VERSION that ran
                            // them; after an edit the latest session lives under an older
                            // version id, so resolve it across all versions of this workout.
                            val workoutHistory = WorkoutManager.workoutVersionIds(it, workoutStore.workouts)
                                .mapNotNull { versionId ->
                                    workoutHistoryDao.getLatestWorkoutHistoryByWorkoutId(versionId)
                                }
                                .maxByOrNull { history -> history.startTime }
                                ?: return@forEach
                            // The latest session may have run under an older version whose
                            // exercise ids differ; derive infos/record from that version.
                            val sessionWorkout = workoutStore.workouts.firstOrNull { w -> w.id == workoutHistory.workoutId } ?: it
                            val setHistories =
                                setHistoryDao.getSetHistoriesByWorkoutHistoryId(workoutHistory.id)
                            val exercises = sessionWorkout.workoutComponents.filterIsInstance<Exercise>() + sessionWorkout.workoutComponents.filterIsInstance<Superset>().flatMap { it.exercises }
                            val exerciseInfos = exercises.mapNotNull { exercise ->
                                getExerciseInfoDao().getExerciseInfoById(exercise.id)
                            }

                            val workoutRecord = workoutRecordDao.getWorkoutRecordByWorkoutHistoryId(workoutHistory.id)
                            val exerciseSessionProgressions = exerciseSessionProgressionDao.getByWorkoutHistoryId(workoutHistory.id)

                            val errorLogs = try {
                                (context.applicationContext as? MyApplication)?.getErrorLogs() ?: emptyList()
                            } catch (e: Exception) {
                                Log.e(TAG, "Error getting error logs", e)
                                emptyList()
                            }

                            val (success, _) = sendWorkoutHistoryStore(
                                dataClient!!,
                                WorkoutHistoryStore(
                                    WorkoutHistory = workoutHistory,
                                    SetHistories = setHistories,
                                    ExerciseInfos = exerciseInfos,
                                    WorkoutRecord = workoutRecord,
                                    ExerciseSessionProgressions = exerciseSessionProgressions,
                                    ErrorLogs = errorLogs,
                                    RestHistories = restHistoryDao.getByWorkoutHistoryIdOrdered(workoutHistory.id),
                                    correctionBaseDigests = CompletionCorrectionLedger.baseDigests(context, workoutHistory.id)
                                ),
                                context
                            )
                            
                            // Clear error logs after successful send
                            if (success && errorLogs.isNotEmpty()) {
                                try {
                                    (context.applicationContext as? MyApplication)?.clearErrorLogs()
                                } catch (e: Exception) {
                                    Log.e(TAG, "Error clearing error logs", e)
                                }
                            }
                            
                            statuses.add(success)
                        } catch (e: Exception) {
                            Log.e(TAG, "Error sending workout data for ${it.id}", e)
                            statuses.add(false)
                            Log.d(TAG, "Detailed sync error: ${e.message}")
                            withContext(Dispatchers.Main) {
                                showSyncFailedToastIfInactive(context)
                            }
                        }
                    }
                }
            } catch (e: Exception) {
                Log.e(TAG, "Error in sendAll", e)
                Log.d(TAG, "Detailed sync error: ${e.message}")
                withContext(Dispatchers.Main) {
                    showSyncFailedToastIfInactive(context)
                }
            }
        }
    }

    /**
     * Re-sends only completed workout histories that were produced on Wear and are still pending
     * confirmation from the phone.
     */
    fun sendUnsyncedHistories(context: Context) {
        launchIO {
            val allPendingIds = getPendingWorkoutHistoryIds(context)
            val completedByProfile = Profiles.profiles(context).associate { profile ->
                profile.id to AppDatabase.getDatabase(context, profile.id)
                    .workoutHistoryDao().getCompletedWorkoutHistoryIds().toSet()
            }
            val ownership = resolvePendingHistoryOwners(allPendingIds, completedByProfile)
            val activeProfileId = Profiles.activeProfileId(context)
            val validPendingIds = ownership.owners.filterValues { it == activeProfileId }.keys
            // Never prune another profile's entries or guess when the same ID has multiple owners.
            if ((allPendingIds - validPendingIds).isNotEmpty()) {
                WorkoutHistorySyncWorker.enqueue(context.applicationContext)
            }
            withContext(Dispatchers.Main) {
                handleWearWorkoutHistorySyncDecision(
                    WearOutboundWorkoutHistorySyncCoordinator.runStartupResend(validPendingIds),
                    context.applicationContext
                )
            }
        }
    }

    private fun sendWorkoutHistoryToPhone(
        context: Context,
        reason: WearWorkoutHistorySyncReason,
        onEnd: (Boolean) -> Unit = {}
    ): Job {
        return launchIO {
            try {
                if (!checkConnection(context)) {
                    withContext(Dispatchers.Main) {
                        handleMissingPhoneConnection(context, onEnd)
                    }
                    return@launchIO
                }

                withContext(Dispatchers.Main) {
                    beginPhoneSync()
                }

                val workoutHistory = resolveWorkoutHistoryForSync()

                if (workoutHistory == null) {
                    withContext(Dispatchers.Main) {
                        finishPhoneSync(success = false, onEnd = onEnd)
                    }
                    return@launchIO
                }

                val workoutHistoryStore = buildWorkoutHistoryStoreForSelectedWorkout(workoutHistory)
                val transactionId = createSyncTransactionIdIfNeeded(workoutHistory, workoutHistoryStore.correctionBaseDigests)
                Log.d(
                    WORKOUT_SYNC_LOG_TAG,
                    "SYNC_TRACE event=direct_send side=wear channel=history reason=${reason.wireValue} historyId=${workoutHistory.id} tx=$transactionId"
                )
                val (success, _) = dataClient?.let {
                    sendWorkoutHistoryStore(
                        it,
                        workoutHistoryStore,
                        context,
                        transactionId
                    )
                } ?: Pair(false, "")

                if (success && workoutHistory.isDone) {
                    PendingWorkoutHistorySyncTracker.acknowledge(context, workoutHistory.id, workoutHistoryStore.correctionBaseDigests)
                }

                withContext(Dispatchers.Main) {
                    finishPhoneSync(success = success, onEnd = onEnd)
                }
            } catch (e: Exception) {
                Log.e(TAG, "Error sending workout history to phone for reason=${reason.wireValue}", e)
                withContext(NonCancellable + Dispatchers.Main) {
                    Log.d(TAG, "Detailed sync error: ${e.message}")
                    finishPhoneSync(success = false, onEnd = onEnd)
                }
            }
        }
    }

    private fun beginPhoneSync() {
        _isSyncingToPhone.value = true
        startIsSyncingToPhoneTimeout()
    }

    private fun finishPhoneSync(success: Boolean, onEnd: (Boolean) -> Unit) {
        _isSyncingToPhone.value = false
        cancelSyncTimeouts()
        onEnd(success)
    }

    private fun handleMissingPhoneConnection(context: Context, onEnd: (Boolean) -> Unit) {
        if (!isWorkoutActive()) {
            // Toast disabled: "Connect your phone to sync."
            // Toast.makeText(context, "Connect your phone to sync.", Toast.LENGTH_SHORT).show()
        }
        onEnd(false)
    }

    private suspend fun resolveWorkoutHistoryForSync(): com.gabstra.myworkoutassistant.shared.WorkoutHistory? {
        val persistedCurrentHistory = currentWorkoutHistory?.id?.let { workoutHistoryDao.getWorkoutHistoryById(it) }
        // Match across all versions: a session recorded before an edit lives under an
        // older version id of the same workout.
        val versionIds = WorkoutManager.workoutVersionIds(selectedWorkout.value, workoutStore.workouts)
        val latestUnfinishedHistory = versionIds
            .mapNotNull { workoutHistoryDao.getLatestWorkoutHistoryByWorkoutId(it, isDone = false) }
            .maxByOrNull { history -> history.startTime }
        val latestCompletedHistory = versionIds
            .mapNotNull { workoutHistoryDao.getLatestWorkoutHistoryByWorkoutId(it, isDone = true) }
            .maxByOrNull { history -> history.startTime }

        return if (workoutState.value is WorkoutState.Completed) {
            latestCompletedHistory ?: persistedCurrentHistory ?: latestUnfinishedHistory
        } else {
            persistedCurrentHistory ?: latestUnfinishedHistory ?: latestCompletedHistory
        }
    }

    /**
     * Loads the most recent normally completed prior session for the selected logical workout.
     *
     * The active/in-progress history id is excluded even though [selectLastCompletedSession] already
     * requires a completed record, so an in-progress session can never be shown as "last session".
     * Only rows from the active profile database are read; nothing is written.
     */
    internal suspend fun loadLastCompletedSessionSnapshot(workoutGlobalId: UUID): LastCompletedSession? =
        withContext(Dispatchers.IO) {
            val activeHistoryId = currentWorkoutHistory?.id ?: _workoutRecord?.workoutHistoryId
            val history = selectLastCompletedSession(
                histories = workoutHistoryDao.getAllWorkoutHistoriesByIsDone(),
                workoutGlobalId = workoutGlobalId,
                currentWorkoutHistoryId = activeHistoryId,
            ) ?: return@withContext null
            LastCompletedSession(
                history = history,
                setHistories = setHistoryDao.getSetHistoriesByWorkoutHistoryIdOrdered(history.id),
                restHistories = restHistoryDao.getByWorkoutHistoryIdOrdered(history.id),
            )
        }

    private suspend fun buildWorkoutHistoryStoreForSelectedWorkout(
        workoutHistory: com.gabstra.myworkoutassistant.shared.WorkoutHistory
    ): WorkoutHistoryStore {
        val selectedWorkoutSnapshot = selectedWorkout.value
        return WorkoutHistoryStore(
            WorkoutHistory = workoutHistory,
            SetHistories = setHistoryDao.getSetHistoriesByWorkoutHistoryId(workoutHistory.id),
            ExerciseInfos = loadExerciseInfos(selectedWorkoutSnapshot),
            WorkoutRecord = workoutRecordDao.getWorkoutRecordByWorkoutId(selectedWorkoutSnapshot.id),
            ExerciseSessionProgressions = exerciseSessionProgressionDao.getByWorkoutHistoryId(workoutHistory.id),
            RestHistories = restHistoryDao.getByWorkoutHistoryIdOrdered(workoutHistory.id),
            correctionBaseDigests = resolveSyncContext(null)?.let { CompletionCorrectionLedger.baseDigests(it, workoutHistory.id) }
        )
    }

    private suspend fun loadExerciseInfos(workout: com.gabstra.myworkoutassistant.shared.Workout): List<ExerciseInfo> {
        val exercises = workout.workoutComponents.filterIsInstance<Exercise>() +
            workout.workoutComponents.filterIsInstance<Superset>().flatMap { it.exercises }
        if (exercises.isEmpty()) return emptyList()
        val exerciseInfosById = getExerciseInfoDao()
            .getExerciseInfosByIds(exercises.map { it.id }.distinct())
            .associateBy { it.id }
        return exercises.mapNotNull { exerciseInfosById[it.id] }
    }

    private fun createSyncTransactionIdIfNeeded(
        workoutHistory: com.gabstra.myworkoutassistant.shared.WorkoutHistory, bases: List<String>?
    ): String? {
        if (!workoutHistory.isDone) return null
        return UUID.randomUUID().toString().also { registerPendingSyncTransaction(it, workoutHistory.id, bases) }
    }

    private fun showSyncFailedToastIfInactive(context: Context) {
        if (!isWorkoutActive()) {
            // Toast disabled: "Couldn't sync with your phone. Try again."
            // Toast.makeText(context, "Couldn't sync with your phone. Try again.", Toast.LENGTH_LONG).show()
        }
    }

    private fun showSyncRetryingToastIfInactive(context: Context) {
        if (!isWorkoutActive()) {
            // Toast disabled: "Sync is retrying in background."
            // Toast.makeText(context, "Sync is retrying in background.", Toast.LENGTH_SHORT).show()
        }
    }

    override fun startWorkout(): Boolean {
        if (FreeformRecordingService.state.value.isActive) {
            applicationContext?.let {
                Toast.makeText(
                    it,
                    it.getString(R.string.freeform_recording_stop_before_workout),
                    Toast.LENGTH_SHORT
                ).show()
            }
            return false
        }
        _headerDisplayMode.intValue = 0
        _suppressWorkoutNotification.value = false
        _hrDisplayMode.intValue = 0
        _isRestTimerPageVisible.value = true
        return super.startWorkout()
    }

    override fun goToNextState() {
        stopActiveTimerForCurrentState()
        super.goToNextState()
        restartCurrentRestStateForManualNavigation()
        reEvaluateDimmingForCurrentState()
        syncWearActiveStateAfterTransition()
    }

    // Superset container timer cues (cap expiry, round boundary); WorkoutScreen wires
    // this to haptics because HapticsViewModel is UI-scoped.
    private var supersetCueHook: (() -> Unit)? = null

    fun setSupersetCueHook(hook: (() -> Unit)?) {
        supersetCueHook = hook
    }

    override fun onSupersetCapExpired(supersetId: UUID) {
        supersetCueHook?.invoke()
        super.onSupersetCapExpired(supersetId)
    }

    override fun onSupersetRoundBoundary(supersetId: UUID) {
        supersetCueHook?.invoke()
        super.onSupersetRoundBoundary(supersetId)
    }

    /**
     * Wear-specific navigation entrypoint that ensures active timer services are not left running
     * when navigating backward to a previous set.
     */
    fun goToPreviousSetWear() {
        stopActiveTimerForCurrentState()
        goToPreviousSet()
        restartCurrentRestStateForManualNavigation()
        reEvaluateDimmingForCurrentState()
    }

    /** Wear entrypoint: choose the rotation start of a MEMBER-cadence EMOM block. */
    fun setSupersetStartMemberWear(supersetId: UUID, memberIndex: Int) {
        stopActiveTimerForCurrentState()
        setSupersetStartMember(supersetId, memberIndex)
        reEvaluateDimmingForCurrentState()
    }

    /** Wear entrypoint: set the full member order of a MEMBER-cadence EMOM block. */
    fun setSupersetRotationOrderWear(supersetId: UUID, order: List<Int>) {
        stopActiveTimerForCurrentState()
        setSupersetRotationOrder(supersetId, order)
        reEvaluateDimmingForCurrentState()
    }

    /**
     * Wear-specific navigation entrypoint that ensures active timer services are not left running
     * when navigating backward across non-rest states.
     */
    fun goToPreviousNonRestStateWear() {
        stopActiveTimerForCurrentState()
        goToPreviousNonRestState()
        restartCurrentRestStateForManualNavigation()
        reEvaluateDimmingForCurrentState()
    }

    fun skipCurrentExerciseWear(context: Context? = null, onEnd: suspend () -> Unit = {}) {
        stopActiveTimerForCurrentState()
        skipCurrentExercise(context) {
            restartCurrentRestStateForManualNavigation()
            reEvaluateDimmingForCurrentState()
            onEnd()
        }
    }

    fun finishWorkoutEarlyWear(context: Context? = null, onEnd: suspend () -> Unit = {}) {
        stopActiveTimerForCurrentState()
        finishWorkoutEarly(context) {
            reEvaluateDimmingForCurrentState()
            onEnd()
        }
    }

    private fun stopActiveTimerForCurrentState() {
        when (val currentState = workoutState.value) {
            is WorkoutState.Set -> {
                if (currentState.set is TimedDurationSet || currentState.set is EnduranceSet) {
                    workoutTimerService.unregisterTimer(currentState.set.id)
                    currentState.startTime = null
                }
            }

            is WorkoutState.Rest -> {
                workoutTimerService.unregisterTimer(currentState.set.id)
                currentState.startTime = null
            }

            else -> Unit
        }
    }

    private fun restartCurrentRestStateForManualNavigation() {
        val currentState = workoutState.value as? WorkoutState.Rest ?: return
        val originalSetData = currentState.currentSetData as? RestSetData ?: return
        val setData = normalizeRestTimerBounds(originalSetData)
        if (setData != originalSetData) {
            currentState.currentSetData = setData
        }
        if (setData.endTimer == setData.startTimer && currentState.startTime == null) return

        workoutTimerService.unregisterTimer(currentState.set.id)
        currentState.currentSetData = setData.copy(endTimer = setData.startTimer)
        currentState.startTime = null
    }

    /**
     * Wear OS layer on top of shared resume: loads checkpoint and runtime snapshot from platform
     * store, then runs shared [resumeWorkoutFromRecord]. In [onEnd], applies recovery (restore
     * state machine from snapshot or move to checkpoint state, timer/calibration options).
     */
    override fun resumeWorkoutFromRecord(
        onEnd: suspend () -> Unit,
        onRejected: suspend (WorkoutStartBlocker?) -> Unit,
    ) {
        _headerDisplayMode.intValue = 0
        _suppressWorkoutNotification.value = false
        _hrDisplayMode.intValue = 0
        _isRestTimerPageVisible.value = true
        skipNextResumeLastState = false
        val historyId = pendingResumeWorkoutHistoryId ?: _workoutRecord?.workoutHistoryId
        val checkpoint = (pendingRecoveryCheckpoint ?: getSavedRecoveryCheckpoint())?.takeIf {
            it.workoutId == selectedWorkout.value.id &&
                (it.workoutHistoryId == null || it.workoutHistoryId == historyId)
        }
        val runtimeSnapshot = checkpointStore()
            ?.takeIf { checkpoint != null }
            ?.loadRuntimeSnapshotJson()
            ?.let { WorkoutRecoverySnapshotCodec.decode(it) }
        val recoveryOptions = pendingRecoveryResumeOptions

        launchSessionHydration(SessionHydrationTrigger.EXPLICIT_RESUME) {
            val outcome = resumeWorkoutFromRecordInternal {
                applyRecoveryFromCheckpoint(
                    checkpoint = checkpoint,
                    runtimeSnapshot = runtimeSnapshot,
                    recoveryOptions = recoveryOptions,
                    onEnd = onEnd
                )
            }
            if (outcome == SessionResumeOutcome.RESUMED) {
                val context = applicationContext
                val resumedId = currentWorkoutHistory?.id
                if (context != null && resumedId != null) {
                    checkpointStore()?.setDismissed(Profiles.activeProfileId(context), resumedId, false)
                }
            } else {
                // The shared boundary rejected the template. Do not restore the stale runtime
                // snapshot; keep the persisted checkpoint so the user can edit or discard it.
                pendingRecoveryCheckpoint = null
                pendingRecoveryResumeOptions = RecoveryResumeOptions()
                _showRecoveredWorkoutNotice.value = false
                onRejected(workoutStartBlocker.value)
            }
        }
    }

    /**
     * Applies process-death recovery after shared resume: restores state machine from [runtimeSnapshot]
     * or moves to [checkpoint] state, then applies [recoveryOptions] (timer continue/restart, calibration).
     */
    private suspend fun applyRecoveryFromCheckpoint(
        checkpoint: WorkoutRecoveryCheckpoint?,
        runtimeSnapshot: DecodedRecoveryRuntimeSnapshot?,
        recoveryOptions: RecoveryResumeOptions,
        onEnd: suspend () -> Unit
    ) {
        val selectedWorkoutId = selectedWorkout.value.id
        val shouldRestartCalibration = checkpoint != null &&
            checkpoint.workoutId == selectedWorkoutId &&
            recoveryOptions.calibrationChoice == CalibrationRecoveryChoice.RESTART &&
            (
                checkpoint.stateType == RecoveryStateType.CALIBRATION_LOAD ||
                    checkpoint.stateType == RecoveryStateType.CALIBRATION_RIR ||
                    checkpoint.isCalibrationSetExecution
                )

        var recoveryApplied = false

        if (!shouldRestartCalibration &&
            runtimeSnapshot != null &&
            runtimeSnapshot.workoutId == selectedWorkoutId
        ) {
            recoveryApplied = restoreRecoveryStateMachine(
                sequence = runtimeSnapshot.sequenceItems,
                currentIndex = runtimeSnapshot.currentIndex,
                activateSession = false,
                rotationOrders = runtimeSnapshot.rotationOrders,
            )
        }

        if (!recoveryApplied && checkpoint != null && checkpoint.workoutId == selectedWorkoutId) {
            val targetStateType = if (shouldRestartCalibration) {
                RecoveryStateType.CALIBRATION_LOAD.name
            } else {
                checkpoint.stateType.name
            }
            recoveryApplied = moveToRecoveredState(
                stateType = targetStateType,
                exerciseId = checkpoint.exerciseId,
                setId = checkpoint.setId,
                setIndex = checkpoint.setIndex,
                restOrder = checkpoint.restOrder,
                activateSession = false,
            )
        }

        if (recoveryApplied && checkpoint != null && checkpoint.workoutId == selectedWorkoutId) {
            val expectedStateType = if (shouldRestartCalibration) {
                RecoveryStateType.CALIBRATION_LOAD
            } else {
                checkpoint.stateType
            }
            val stateAligned = doesCurrentStateMatchRecoveryType(expectedStateType)
            if (!stateAligned) {
                recoveryApplied = moveToRecoveredState(
                    stateType = expectedStateType.name,
                    exerciseId = checkpoint.exerciseId,
                    setId = checkpoint.setId,
                    setIndex = checkpoint.setIndex,
                    restOrder = checkpoint.restOrder,
                    activateSession = false,
                )
            }
        }

        if (recoveryApplied) {
            if (shouldRestartCalibration) {
                resetCurrentCalibrationLoadSelectionState()
                checkpointStore()?.clearRuntimeSnapshot()
                clearRuntimeSnapshotPersistenceTracking()
            }
            applyTimerRecoveryChoice(recoveryOptions.timerChoice)
            recalculatePlatesForCurrentExerciseAfterRecoveryIfNeeded()
            if (selectedWorkout.value.usesExternalHeartRateDevice) {
                // Leave user on the external heart-rate prep screen so they can connect or skip
                markPreparingDataLoaded()
                rebuildScreenState()
            } else {
                enterResumingPhase()
                resumeWorkout()
            }
            skipNextResumeLastState = true
            pendingPostRecoveryTimerReanchor =
                recoveryOptions.timerChoice == TimerRecoveryChoice.CONTINUE
            _showRecoveredWorkoutNotice.value = true
        }

        pendingRecoveryCheckpoint = null
        pendingRecoveryResumeOptions = RecoveryResumeOptions()
        sendImmediateWorkoutSessionHeartbeatIfPossible()
        lightScreenUp()
        onEnd()
    }

    private fun doesCurrentStateMatchRecoveryType(stateType: RecoveryStateType): Boolean {
        val state = workoutState.value
        return when (stateType) {
            RecoveryStateType.SET -> state is WorkoutState.Set
            RecoveryStateType.REST -> state is WorkoutState.Rest
            RecoveryStateType.CALIBRATION_LOAD -> state is WorkoutState.CalibrationLoadSelection
            RecoveryStateType.CALIBRATION_RIR -> state is WorkoutState.CalibrationRIRSelection
            RecoveryStateType.AUTO_REGULATION_RIR -> state is WorkoutState.AutoRegulationRIRSelection
            RecoveryStateType.UNKNOWN -> false
        }
    }

    private fun applyTimerRecoveryChoice(choice: TimerRecoveryChoice) {
        when (val state = workoutState.value) {
            is WorkoutState.Set -> {
                when (val setData = state.currentSetData) {
                    is TimedDurationSetData -> {
                        val normalizedSetData = normalizeTimedDurationTimerBounds(setData)
                        if (normalizedSetData != setData) {
                            state.currentSetData = normalizedSetData
                        }
                        if (choice == TimerRecoveryChoice.RESTART) {
                            state.currentSetData = normalizedSetData.copy(endTimer = normalizedSetData.startTimer)
                            state.startTime = null
                            workoutTimerService.unregisterTimer(state.set.id)
                        } else {
                            reanchorTimedDurationStartTime(state, normalizedSetData)
                        }
                    }

                    is EnduranceSetData -> {
                        if (choice == TimerRecoveryChoice.RESTART) {
                            state.currentSetData = setData.copy(endTimer = 0)
                            state.startTime = null
                            workoutTimerService.unregisterTimer(state.set.id)
                        } else {
                            reanchorEnduranceStartTime(state, setData)
                        }
                    }
                    else -> Unit
                }
            }

            is WorkoutState.Rest -> {
                val setData = normalizeRestTimerBounds(state.currentSetData as? RestSetData ?: return)
                if (setData != state.currentSetData) {
                    state.currentSetData = setData
                }
                if (choice == TimerRecoveryChoice.RESTART) {
                    state.currentSetData = setData.copy(endTimer = setData.startTimer)
                    state.startTime = null
                    workoutTimerService.unregisterTimer(state.set.id)
                } else {
                    reanchorRestStartTime(state, setData)
                }
            }

            else -> Unit
        }

    }

    fun applyPostRecoveryTimerReanchorIfNeeded() {
        if (!pendingPostRecoveryTimerReanchor) return
        pendingPostRecoveryTimerReanchor = false

        when (val state = workoutState.value) {
            is WorkoutState.Set -> when (val setData = state.currentSetData) {
                is TimedDurationSetData -> reanchorTimedDurationStartTime(
                    state,
                    normalizeTimedDurationTimerBounds(setData)
                )
                is EnduranceSetData -> reanchorEnduranceStartTime(state, setData)
                else -> Unit
            }
            is WorkoutState.Rest -> {
                val setData = normalizeRestTimerBounds(state.currentSetData as? RestSetData ?: return)
                reanchorRestStartTime(state, setData)
            }
            else -> Unit
        }
    }

    private fun reanchorTimedDurationStartTime(state: WorkoutState.Set, setData: TimedDurationSetData) {
        val normalizedSetData = normalizeTimedDurationTimerBounds(setData)
        val elapsedMillis = (normalizedSetData.startTimer - normalizedSetData.endTimer).coerceAtLeast(0)
        state.startTime = LocalDateTime.now()
            .minusNanos(elapsedMillis.toLong() * 1_000_000L)
    }

    private fun reanchorEnduranceStartTime(state: WorkoutState.Set, setData: EnduranceSetData) {
        val elapsedMillis = setData.endTimer.coerceAtLeast(0)
        state.startTime = LocalDateTime.now()
            .minusNanos(elapsedMillis.toLong() * 1_000_000L)
    }

    private fun reanchorRestStartTime(state: WorkoutState.Rest, setData: RestSetData) {
        val normalizedSetData = normalizeRestTimerBounds(setData)
        val elapsedSeconds = (normalizedSetData.startTimer - normalizedSetData.endTimer).coerceAtLeast(0)
        state.startTime = LocalDateTime.now().minusSeconds(elapsedSeconds.toLong())
    }

    private fun normalizeRestTimerBounds(data: RestSetData): RestSetData {
        val normalizedStart = data.startTimer.coerceAtLeast(0)
        val normalizedEnd = data.endTimer.coerceIn(0, normalizedStart)
        return if (normalizedStart == data.startTimer && normalizedEnd == data.endTimer) {
            data
        } else {
            data.copy(startTimer = normalizedStart, endTimer = normalizedEnd)
        }
    }

    private fun normalizeTimedDurationTimerBounds(data: TimedDurationSetData): TimedDurationSetData {
        val normalizedStart = data.startTimer.coerceAtLeast(0)
        val normalizedEnd = data.endTimer.coerceIn(0, normalizedStart)
        return if (normalizedStart == data.startTimer && normalizedEnd == data.endTimer) {
            data
        } else {
            data.copy(startTimer = normalizedStart, endTimer = normalizedEnd)
        }
    }

    private fun resetCurrentCalibrationLoadSelectionState() {
        val state = workoutState.value as? WorkoutState.CalibrationLoadSelection ?: return
        state.currentSetData = initializeSetData(state.calibrationSet)
    }

    private fun toEpochMillis(dateTime: LocalDateTime): Long {
        return dateTime.atZone(java.time.ZoneId.systemDefault()).toInstant().toEpochMilli()
    }

    override fun pushAndStoreWorkoutData(
        isDone: Boolean,
        context: Context?,
        forceNotSend: Boolean,
        endReason: com.gabstra.myworkoutassistant.shared.workout.model.WorkoutSessionEndReason,
        preferredHistoryId: UUID?,
        onEnd: suspend () -> Unit
    ) {
        Log.d(WORKOUT_SYNC_LOG_TAG, "pushAndStoreWorkoutData called: isDone=$isDone, forceNotSend=$forceNotSend")
        super.pushAndStoreWorkoutData(isDone, context, forceNotSend, endReason, preferredHistoryId) {
            val currentState = workoutState.value
            val completedHistoryId = currentWorkoutHistory?.takeIf { it.isDone }?.id
            if (isDone) {
                val syncContext = resolveSyncContext(context)
                if (syncContext != null && completedHistoryId != null) {
                    enqueuePendingWorkoutHistoryId(syncContext, completedHistoryId)
                }
                // Sensor-session capture sync is independent of the history channel: enqueue the
                // WorkManager retry worker without blocking the workout-history sync path.
                syncContext?.let { SensorSessionSyncWorker.enqueue(it) }
            }
            if (currentState is WorkoutState.Set) {
                upsertWorkoutRecord(currentState.exerciseId, currentState.setIndex)
            }

            if (!forceNotSend) {
                Log.d(
                    WORKOUT_SYNC_LOG_TAG,
                    "SYNC_TRACE event=push_store side=wear isDone=$isDone forceNotSend=$forceNotSend state=$currentState"
                )
                Log.d(WORKOUT_SYNC_LOG_TAG, "pushAndStoreWorkoutData: currentState=$currentState")
                val syncRequestMode = resolveWorkoutHistorySyncRequestMode(
                    currentState = currentState,
                    isDone = isDone
                )

                when (syncRequestMode) {
                    WorkoutHistorySyncRequestMode.Immediate -> {
                        requestImmediateWorkoutHistorySync(context, completedHistoryId)
                    }
                    WorkoutHistorySyncRequestMode.Debounced -> {
                        requestWorkoutHistorySync(context)
                    }
                    null -> {
                        Log.d(WORKOUT_SYNC_LOG_TAG, "pushAndStoreWorkoutData: no sync requested for state=$currentState")
                    }
                }
            }
            onEnd()
        }
    }

    override suspend fun onWorkoutDefinitionChanged(
        updatedWorkoutStore: WorkoutStore,
        editIntent: WatchWorkoutDefinitionEditIntent?,
    ) {
        Log.d(WORKOUT_SYNC_LOG_TAG, "Syncing workout definition change to phone")
        val client = dataClient ?: return
        val context = applicationContext ?: return
        viewModelScope.launch(Dispatchers.IO) {
            runCatching {
                WorkoutHistoryTransferCoordinator.sendMutex.withLock {
                    sendWorkoutStore(
                        client,
                        updatedWorkoutStore,
                        Profiles.activeProfileId(context),
                        editIntent,
                    )
                }
            }.onFailure { exception ->
                Log.e(WORKOUT_SYNC_LOG_TAG, "Failed to sync updated workout store after definition change", exception)
                // Keep the local edit but tell the user it did not reach the phone. The phone stays
                // authoritative; no destructive local rollback is attempted from here.
                withContext(Dispatchers.Main) {
                    Toast.makeText(
                        context,
                        context.getString(R.string.wear_sync_failed_try_again),
                        Toast.LENGTH_LONG,
                    ).show()
                }
            }
        }
    }

    override suspend fun onWorkoutDefinitionPersistRejected(reason: String) {
        Log.e(WORKOUT_SYNC_LOG_TAG, "Workout definition edit rejected locally: $reason")
        val context = applicationContext ?: return
        withContext(Dispatchers.Main) {
            Toast.makeText(
                context,
                context.getString(R.string.wear_sync_failed_try_again),
                Toast.LENGTH_LONG,
            ).show()
        }
    }

    /**
     * Immediately flushes any pending debounced sync operation.
     * Should be called on navigation or lifecycle events to ensure data is synced.
     * Only flushes if phone is connected to prevent sync attempts when mobile app is uninstalled.
     */
    fun flushWorkoutSync() {
        flushWorkoutSync(WearWorkoutLifecycleFlushSource.Navigation)
    }

    internal fun flushWorkoutSync(source: WearWorkoutLifecycleFlushSource) {
        val syncContext = resolveSyncContext(null)
        val pendingHistoryIds = syncContext?.let(::getPendingWorkoutHistoryIds) ?: emptySet()
        if (
            pendingHistoryIds.isNotEmpty() &&
            activeDirectSyncClaim?.reason == WearWorkoutHistorySyncReason.DebouncedIntermediate
        ) {
            WearOutboundWorkoutHistorySyncCoordinator.cancelInFlightIntermediateSync()
            activeDirectSyncJob?.cancel()
            activeDirectSyncJob = null
            activeDirectSyncClaim = null
            Log.d(
                WORKOUT_SYNC_LOG_TAG,
                "SYNC_TRACE event=sync_preempt side=wear from=debounced_intermediate to=lifecycle_flush source=${source.name.lowercase()}"
            )
        }
        Log.d(
            WORKOUT_SYNC_LOG_TAG,
            "SYNC_TRACE event=sync_schedule side=wear stage=lifecycle_flush reason=lifecycle_flush source=${source.name.lowercase()} pending=${_hasPendingWorkoutSync.value} pendingHistoryCount=${pendingHistoryIds.size}"
        )
        handleWearWorkoutHistorySyncDecision(
            WearOutboundWorkoutHistorySyncCoordinator.notifyLifecycleFlush(
                source = source,
                pendingHistoryIds = pendingHistoryIds,
                allowIntermediateSync = source != WearWorkoutLifecycleFlushSource.Stop
            ),
            syncContext
        )
    }

    /**
     * Resets sync status to Idle. Called by UI after auto-dismiss.
     */
    fun resetSyncStatus() {
        _syncStatus.value = SyncStatus.Idle
    }
    
    /**
     * Checks if a workout is currently active.
     * Returns false if workoutState is Completed, true otherwise.
     */
    private fun isWorkoutActive(): Boolean {
        val state = workoutState.value
        return state !is WorkoutState.Completed
    }

    private fun resolveSyncContext(context: Context?): Context? {
        return context?.applicationContext ?: applicationContext
    }

    private fun requestWorkoutHistorySync(context: Context?) {
        handleWearWorkoutHistorySyncDecision(
            WearOutboundWorkoutHistorySyncCoordinator.requestDebouncedIntermediateSync(),
            resolveSyncContext(context)
        )
    }

    private fun requestImmediateWorkoutHistorySync(context: Context?, completedHistoryId: UUID?) {
        handleWearWorkoutHistorySyncDecision(
            WearOutboundWorkoutHistorySyncCoordinator.requestCompletedWorkoutSync(completedHistoryId),
            resolveSyncContext(context)
        )
    }

    private fun syncWearActiveStateAfterTransition() {
        if (sessionPhase.value != com.gabstra.myworkoutassistant.shared.workout.ui.WorkoutSessionPhase.ACTIVE) {
            return
        }
        val syncState = resolveWearActiveSessionSyncState(
            currentState = workoutState.value,
            existingRecord = _workoutRecord
        ) ?: return

        launchIO {
            upsertWorkoutRecordNow(
                exerciseId = syncState.exerciseId,
                setIndex = syncState.setIndex,
                lastKnownSessionStateOverride = syncState.sessionState
            )
            sendImmediateWorkoutSessionHeartbeatIfPossible()
        }
    }

    private fun startDirectWorkoutHistorySync(
        syncContext: Context?,
        claim: WearDirectHistorySyncClaim
    ) {
        if (syncContext == null) {
            _hasPendingWorkoutSync.value = WearOutboundWorkoutHistorySyncCoordinator.hasPendingSyncWork()
            return
        }
        activeDirectSyncClaim = claim
        _hasPendingWorkoutSync.value = true
        _syncStatus.value = SyncStatus.Syncing
        startSyncStatusTimeout()
        Log.d(
            WORKOUT_SYNC_LOG_TAG,
            "SYNC_TRACE event=sync_claim side=wear stage=direct reason=${claim.reason.wireValue} claimedHistoryCount=${claim.claimedHistoryIds.size}"
        )

        if (claim.claimedHistoryIds.isNotEmpty()) {
            val appScope = applicationScope()
            activeDirectSyncJob = if (appScope != null) {
                appScope.launch {
                    val client = dataClient
                    val success = if (client == null) {
                        false
                    } else {
                        val result = WearCompletedHistorySyncSender.send(
                            context = syncContext,
                            dataClient = client,
                            historyIds = claim.claimedHistoryIds,
                            reason = claim.reason,
                            profileId = Profiles.activeProfileId(syncContext),
                            transactionRegistrar = ::registerPendingSyncTransaction
                        )
                        result.acknowledge(syncContext)
                        result.failedHistoryIds.isEmpty() &&
                            result.attemptedHistoryIds == claim.claimedHistoryIds
                    }
                    withContext(Dispatchers.Main) {
                        handlePostDirectSyncDecisions(syncContext, claim, success)
                    }
                }
            } else {
                launchIO {
                    val client = dataClient
                    val success = if (client == null) {
                        false
                    } else {
                        val result = WearCompletedHistorySyncSender.send(
                            context = syncContext,
                            dataClient = client,
                            historyIds = claim.claimedHistoryIds,
                            reason = claim.reason,
                            profileId = Profiles.activeProfileId(syncContext),
                            transactionRegistrar = ::registerPendingSyncTransaction
                        )
                        result.acknowledge(syncContext)
                        result.failedHistoryIds.isEmpty() &&
                            result.attemptedHistoryIds == claim.claimedHistoryIds
                    }
                    withContext(Dispatchers.Main) {
                        handlePostDirectSyncDecisions(syncContext, claim, success)
                    }
                }
            }
            return
        }

        activeDirectSyncJob = sendWorkoutHistoryToPhone(syncContext, claim.reason) { success ->
            handlePostDirectSyncDecisions(syncContext, claim, success)
        }
    }

    private fun handlePostDirectSyncDecisions(
        syncContext: Context,
        claim: WearDirectHistorySyncClaim,
        success: Boolean
    ) {
        if (activeDirectSyncClaim != claim) {
            return
        }
        activeDirectSyncJob = null
        activeDirectSyncClaim = null
        val followUpDecisions = WearOutboundWorkoutHistorySyncCoordinator.completeDirectSend(
            claim = claim,
            success = success,
            pendingHistoryIds = getPendingWorkoutHistoryIds(syncContext)
        )
        if (!success && claim.claimedHistoryIds.isNotEmpty()) {
            showSyncRetryingToastIfInactive(syncContext)
        }
        _syncStatus.value = SyncStatus.Idle
        cancelSyncTimeouts()
        _hasPendingWorkoutSync.value = WearOutboundWorkoutHistorySyncCoordinator.hasPendingSyncWork()
        followUpDecisions.forEach { handleWearWorkoutHistorySyncDecision(it, syncContext) }
    }

    private fun handleWearWorkoutHistorySyncDecision(
        decision: WearWorkoutHistorySyncDecision,
        syncContext: Context?
    ) {
        when (decision) {
            WearWorkoutHistorySyncDecision.None -> {
                _hasPendingWorkoutSync.value = WearOutboundWorkoutHistorySyncCoordinator.hasPendingSyncWork()
            }
            is WearWorkoutHistorySyncDecision.ScheduleDebounce -> {
                _hasPendingWorkoutSync.value = true
                _syncStatus.value = SyncStatus.Syncing
                startSyncStatusTimeout()
                Log.d(
                    WORKOUT_SYNC_LOG_TAG,
                    "SYNC_TRACE event=sync_schedule side=wear stage=debounce reason=${decision.reason.wireValue}"
                )
                launchMain {
                    syncDebouncer.schedule {
                        handleWearWorkoutHistorySyncDecision(
                            WearOutboundWorkoutHistorySyncCoordinator.consumeDebouncedIntermediateSync(),
                            syncContext
                        )
                    }
                }
            }
            is WearWorkoutHistorySyncDecision.StartDirect -> {
                Log.d(
                    WORKOUT_SYNC_LOG_TAG,
                    "SYNC_TRACE event=sync_schedule side=wear stage=direct reason=${decision.claim.reason.wireValue} claimedHistoryCount=${decision.claim.claimedHistoryIds.size}"
                )
                launchMain {
                    if (
                        decision.claim.claimedHistoryIds.isNotEmpty() &&
                        activeDirectSyncClaim?.reason == WearWorkoutHistorySyncReason.DebouncedIntermediate
                    ) {
                        WearOutboundWorkoutHistorySyncCoordinator.cancelInFlightIntermediateSync()
                        activeDirectSyncJob?.cancel()
                        activeDirectSyncJob = null
                        activeDirectSyncClaim = null
                        Log.d(
                            WORKOUT_SYNC_LOG_TAG,
                            "SYNC_TRACE event=sync_preempt side=wear from=debounced_intermediate to=${decision.claim.reason.wireValue}"
                        )
                    }
                    if (decision.claim.reason != WearWorkoutHistorySyncReason.DebouncedIntermediate) {
                        syncDebouncer.cancel()
                    }
                    startDirectWorkoutHistorySync(syncContext, decision.claim)
                }
            }
            is WearWorkoutHistorySyncDecision.EnqueueWorker -> {
                if (syncContext != null) {
                    WorkoutHistorySyncWorker.enqueue(syncContext)
                    Log.d(
                        WORKOUT_SYNC_LOG_TAG,
                        "SYNC_TRACE event=worker_enqueue side=wear channel=history reason=${decision.reason.wireValue}"
                    )
                }
                _hasPendingWorkoutSync.value = WearOutboundWorkoutHistorySyncCoordinator.hasPendingSyncWork()
            }
        }
    }
    
    // Workout Plan Helper Methods
    
    fun getWorkoutPlanById(planId: UUID): WorkoutPlan? {
        return workoutStore.workoutPlans.find { it.id == planId }
    }
    
    fun getAllWorkoutPlans(): List<WorkoutPlan> {
        return workoutStore.workoutPlans.sortedWith(
            compareBy<WorkoutPlan>(
                { it.name == UNASSIGNED_PLAN_NAME },
                { it.order }
            )
        )
    }
    
    fun getWorkoutsByPlan(planId: UUID?): List<com.gabstra.myworkoutassistant.shared.Workout> {
        val allWorkouts = workoutStore.workouts.filter { it.enabled && it.isActive }
        return if (planId == null) {
            allWorkouts.filter { it.workoutPlanId == null }
        } else {
            allWorkouts.filter { it.workoutPlanId == planId }
        }
    }

    override fun activeSessionOwnerDevice(): SessionOwnerDevice = SessionOwnerDevice.WEAR
}
