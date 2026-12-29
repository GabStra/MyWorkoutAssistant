package com.gabstra.myworkoutassistant.shared.viewmodels

import com.gabstra.myworkoutassistant.shared.workout.history.CompletedSetCorrection
import com.gabstra.myworkoutassistant.shared.sets.EnduranceSet
import com.gabstra.myworkoutassistant.shared.sets.TimedDurationSet
import com.gabstra.myworkoutassistant.shared.workout.progression.calculateDurationProgression

import android.content.Context
import android.util.Log
import androidx.compose.runtime.mutableDoubleStateOf
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.State
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.gabstra.myworkoutassistant.shared.AppDatabase
import com.gabstra.myworkoutassistant.shared.CompletionSyncMutex
import com.gabstra.myworkoutassistant.shared.ExerciseInfo
import com.gabstra.myworkoutassistant.shared.ExerciseInfoDao
import com.gabstra.myworkoutassistant.shared.ExerciseSessionProgression
import com.gabstra.myworkoutassistant.shared.ExerciseSessionProgressionDao
import com.gabstra.myworkoutassistant.shared.ProgressionMode
import com.gabstra.myworkoutassistant.shared.RecurringWorkoutAuthoring
import com.gabstra.myworkoutassistant.shared.ExternalHeartRateConfig
import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.RestHistoryDao
import com.gabstra.myworkoutassistant.shared.SetHistory
import com.gabstra.myworkoutassistant.shared.SetHistoryDao
import com.gabstra.myworkoutassistant.shared.Workout
import com.gabstra.myworkoutassistant.shared.WorkoutHistory
import com.gabstra.myworkoutassistant.shared.WorkoutHistoryOrigin
import com.gabstra.myworkoutassistant.shared.running.RunningResult
import com.gabstra.myworkoutassistant.shared.WorkoutHistoryDao
import com.gabstra.myworkoutassistant.shared.WorkoutManager.Companion.addSetToExerciseRecursively
import com.gabstra.myworkoutassistant.shared.WorkoutManager.Companion.removeSetsFromExerciseRecursively
import com.gabstra.myworkoutassistant.shared.WorkoutManager.Companion.updateWorkoutComponentsRecursively
import com.gabstra.myworkoutassistant.shared.WorkoutRecord
import com.gabstra.myworkoutassistant.shared.WorkoutRecordDao
import com.gabstra.myworkoutassistant.shared.WorkoutScheduleDao
import com.gabstra.myworkoutassistant.shared.WorkoutStore
import com.gabstra.myworkoutassistant.shared.cycling.effectiveCyclingFtpWatts
import com.gabstra.myworkoutassistant.shared.WorkoutStoreRepository
import com.gabstra.myworkoutassistant.shared.copySetData
import com.gabstra.myworkoutassistant.shared.latestWorkoutHistoryComparator
import com.gabstra.myworkoutassistant.shared.coroutines.DefaultDispatcherProvider
import com.gabstra.myworkoutassistant.shared.coroutines.DispatcherProvider
import com.gabstra.myworkoutassistant.shared.datalayer.StagedPhaseDisplay
import com.gabstra.myworkoutassistant.shared.datalayer.SyncUiGateDevice
import com.gabstra.myworkoutassistant.shared.datalayer.SyncUiGateMetadata
import com.gabstra.myworkoutassistant.shared.datalayer.SyncPhase
import com.gabstra.myworkoutassistant.shared.datalayer.WatchWorkoutDefinitionEditResult
import com.gabstra.myworkoutassistant.shared.datalayer.WatchWorkoutDefinitionEditIntent
import com.gabstra.myworkoutassistant.shared.datalayer.applyWatchWorkoutDefinitionEditLocally
import com.gabstra.myworkoutassistant.shared.equipments.AccessoryEquipment
import com.gabstra.myworkoutassistant.shared.equipments.Barbell
import com.gabstra.myworkoutassistant.shared.equipments.WeightLoadedEquipment
import com.gabstra.myworkoutassistant.shared.equipments.isCompatibleWith
import com.gabstra.myworkoutassistant.shared.getNewSet
import com.gabstra.myworkoutassistant.shared.initializeSetData
import com.gabstra.myworkoutassistant.shared.isSetDataValid
import com.gabstra.myworkoutassistant.shared.findExternalHeartRateConfig
import com.gabstra.myworkoutassistant.shared.round
import com.gabstra.myworkoutassistant.shared.setdata.BodyWeightSetData
import com.gabstra.myworkoutassistant.shared.setdata.EnduranceSetData
import com.gabstra.myworkoutassistant.shared.setdata.RestSetData
import com.gabstra.myworkoutassistant.shared.setdata.SetData
import com.gabstra.myworkoutassistant.shared.setdata.SetSubCategory
import com.gabstra.myworkoutassistant.shared.setdata.TimedDurationSetData
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import com.gabstra.myworkoutassistant.shared.sets.BodyWeightSet
import com.gabstra.myworkoutassistant.shared.sets.RestSet
import com.gabstra.myworkoutassistant.shared.sets.Set
import com.gabstra.myworkoutassistant.shared.sets.WeightSet
import com.gabstra.myworkoutassistant.shared.stores.DefaultExecutedRestStore
import com.gabstra.myworkoutassistant.shared.stores.DefaultExecutedSetStore
import com.gabstra.myworkoutassistant.shared.stores.ExecutedRestStore
import com.gabstra.myworkoutassistant.shared.stores.ExecutedSetStore
import com.gabstra.myworkoutassistant.shared.workout.assembly.WorkoutSetPreparationService
import com.gabstra.myworkoutassistant.shared.workout.assembly.WorkoutSetStateFactory
import com.gabstra.myworkoutassistant.shared.workout.assembly.WorkoutSupersetAssemblyService
import com.gabstra.myworkoutassistant.shared.workout.plates.PlateRecalculationDebouncer
import com.gabstra.myworkoutassistant.shared.workout.model.SessionOwnerDevice
import com.gabstra.myworkoutassistant.shared.workout.model.WATCH_SESSION_STATE_RETURNED_HOME
import com.gabstra.myworkoutassistant.shared.workout.model.WorkoutSessionEndReason
import com.gabstra.myworkoutassistant.shared.workout.model.isNormallyCompleted
import com.gabstra.myworkoutassistant.shared.workout.model.WorkoutSessionStatus
import com.gabstra.myworkoutassistant.shared.workout.model.ownerDeviceOrDefault
import com.gabstra.myworkoutassistant.shared.workout.model.resolveWorkoutSessionStatus
import com.gabstra.myworkoutassistant.shared.workout.persistence.WorkoutPersistenceCoordinator
import com.gabstra.myworkoutassistant.shared.workout.persistence.WorkoutRecordService
import com.gabstra.myworkoutassistant.shared.workout.progression.SessionDecision
import com.gabstra.myworkoutassistant.shared.workout.progression.WorkoutProgressionService
import com.gabstra.myworkoutassistant.shared.workout.state.CalibrationContext
import com.gabstra.myworkoutassistant.shared.workout.state.CalibrationPhase
import com.gabstra.myworkoutassistant.shared.workout.state.ContainerPosition
import com.gabstra.myworkoutassistant.shared.workout.state.RecoveryStateIndexFinder
import com.gabstra.myworkoutassistant.shared.workout.state.ExerciseChildItem
import com.gabstra.myworkoutassistant.shared.workout.state.ProgressionState
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutState
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutStateContainer
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutStateEditor
import com.gabstra.myworkoutassistant.shared.workout.state.exerciseIdOrNull
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutStateMachine
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutStateQueries
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutStateSequenceItem
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutStateSequenceOps
import com.gabstra.myworkoutassistant.shared.workout.rir.applyWorkSetUpdateToState
import com.gabstra.myworkoutassistant.shared.workout.rir.extractWorkWeight
import com.gabstra.myworkoutassistant.shared.workout.rir.updateWorkSetsInExercise
import com.gabstra.myworkoutassistant.shared.workout.rir.withRIR
import com.gabstra.myworkoutassistant.shared.workout.session.ResumptionIndexResult
import com.gabstra.myworkoutassistant.shared.workout.session.WorkoutRefreshService
import com.gabstra.myworkoutassistant.shared.workout.session.WorkoutResumptionService
import com.gabstra.myworkoutassistant.shared.workout.session.WorkoutSessionLifecycleService
import com.gabstra.myworkoutassistant.shared.workout.session.withLastWorkingLoad
import com.gabstra.myworkoutassistant.shared.workout.session.withHistoryPolicyLoads
import com.gabstra.myworkoutassistant.shared.workoutcomponents.LoadHistoryPolicy
import com.gabstra.myworkoutassistant.shared.workout.history.knownDurationSecondsOrNull
import com.gabstra.myworkoutassistant.shared.workout.history.knownStartTimeOrNull
import com.gabstra.myworkoutassistant.shared.workout.session.WorkoutSessionOrchestrator
import com.gabstra.myworkoutassistant.shared.workout.session.SessionResumeOutcome
import com.gabstra.myworkoutassistant.shared.workout.session.WorkoutStartBlocker
import com.gabstra.myworkoutassistant.shared.workout.session.WorkoutStartReadiness
import com.gabstra.myworkoutassistant.shared.workout.session.WorkoutStartReadinessEvaluator
import com.gabstra.myworkoutassistant.shared.workout.session.WorkoutTimerRestoreService
import com.gabstra.myworkoutassistant.shared.workout.session.WorkoutExecutableSets
import com.gabstra.myworkoutassistant.shared.workout.timer.WorkoutTimerService
import com.gabstra.myworkoutassistant.shared.workout.ui.WorkoutResumeInfo
import com.gabstra.myworkoutassistant.shared.workout.ui.resolveWorkoutResumeSetLabel
import com.gabstra.myworkoutassistant.shared.workout.ui.WorkoutScreenState
import com.gabstra.myworkoutassistant.shared.workout.ui.WorkoutSessionPhase
import com.gabstra.myworkoutassistant.shared.workout.display.displayCounterKindForSetState
import com.gabstra.myworkoutassistant.shared.getEffectiveMaxHeartRate
import com.gabstra.myworkoutassistant.shared.utils.CalibrationHelper
import com.gabstra.myworkoutassistant.shared.utils.DoubleProgressionHelper
import com.gabstra.myworkoutassistant.shared.HeartRateSource
import com.gabstra.myworkoutassistant.shared.utils.HrvEstimation
import com.gabstra.myworkoutassistant.shared.utils.StructuredSessionCalories
import com.gabstra.myworkoutassistant.shared.utils.LiveCalorieFreshness
import com.gabstra.myworkoutassistant.shared.utils.LiveCalorieAccumulator
import com.gabstra.myworkoutassistant.shared.utils.PlateCalculator
import com.gabstra.myworkoutassistant.shared.utils.PlateauReason
import com.gabstra.myworkoutassistant.shared.utils.SimpleSet
import com.gabstra.myworkoutassistant.shared.utils.Ternary
import com.gabstra.myworkoutassistant.shared.utils.compareSetListsUnordered
import com.gabstra.myworkoutassistant.shared.utils.estimateKcalPerMinute
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Rest
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Superset
import com.gabstra.myworkoutassistant.shared.workoutcomponents.SupersetCadenceMode
import com.gabstra.myworkoutassistant.shared.workout.assembly.WorkoutSequenceAssembler
import com.gabstra.myworkoutassistant.shared.workout.completion.CompletionAttempt
import com.gabstra.myworkoutassistant.shared.workout.completion.CompletionPushState
import com.gabstra.myworkoutassistant.shared.workout.completion.CompletionPushTracker
import kotlin.coroutines.CoroutineContext
import kotlin.math.roundToInt
import androidx.room.withTransaction
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineExceptionHandler
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.receiveAsFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.async
import kotlinx.coroutines.withContext
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlin.coroutines.EmptyCoroutineContext
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.LocalTime
import java.util.Calendar
import java.util.LinkedList
import java.util.UUID
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.ConcurrentLinkedQueue
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.atomic.AtomicReference

private class ResettableLazy<T>(private val initializer: () -> T) {
    private var _value: T? = null
    private var initialized = false

    fun getValue(): T {
        if (!initialized) {
            _value = initializer()
            initialized = true
        }
        return _value!!
    }

    fun reset() {
        _value = null
        initialized = false
    }
}

internal fun resetTimeSetProgressForNewSession(setData: SetData): SetData = when (setData) {
    is TimedDurationSetData -> setData.copy(
        endTimer = setData.startTimer.coerceAtLeast(0),
        hasBeenExecuted = false
    )
    is EnduranceSetData -> setData.copy(
        endTimer = 0,
        hasBeenExecuted = false
    )
    else -> setData
}

open class WorkoutViewModel(
    internal val dispatchers: DispatcherProvider = DefaultDispatcherProvider,
    private val executedSetStore: ExecutedSetStore = DefaultExecutedSetStore(),
    private val executedRestStore: ExecutedRestStore = DefaultExecutedRestStore()
) : ViewModel() {

    protected enum class SessionHydrationTrigger {
        START,
        EXPLICIT_RESUME,
        SYNC_REHYDRATE
    }
    companion object {
        private const val TAG = "WorkoutViewModel"
    }

    /** Optional handler for unhandled coroutine exceptions (e.g. set by Wear OS to log to file). */
    protected var coroutineExceptionHandler: CoroutineExceptionHandler? = null
        set(value) {
            field = value
        }

    /** CoroutineContext containing the optional exception handler; use when launching root coroutines. */
    protected open fun exceptionContext(): CoroutineContext =
        coroutineExceptionHandler ?: EmptyCoroutineContext

    protected open fun activeSessionOwnerDevice(): SessionOwnerDevice = SessionOwnerDevice.PHONE

    fun launchMain(block: suspend CoroutineScope.() -> Unit): Job =
        viewModelScope.launch(exceptionContext() + dispatchers.main, block = block)

    fun launchIO(block: suspend CoroutineScope.() -> Unit): Job =
        viewModelScope.launch(exceptionContext() + dispatchers.io, block = block)

    fun launchDefault(block: suspend CoroutineScope.() -> Unit): Job =
        viewModelScope.launch(exceptionContext(), block = block)

    private val storeSetDataJob = AtomicReference<Job?>(null)
    private val workoutRecordMutex = Mutex()
    private val workoutPersistenceMutex = Mutex()
    /**
     * Serializes session reset (start/resume) with in-flight completion persistence so a reset
     * cannot let a previous session's push mutate the new session's stores or history.
     */
    private val sessionLifecycleMutex = Mutex()
    protected suspend fun persistCompletedSetCorrection(
        database: AppDatabase,
        expected: SetHistory,
        data: SetData,
        recordBase: (UUID, String) -> Unit
    ): List<SetHistory> = withContext(dispatchers.io) {
        sessionLifecycleMutex.withLock {
            workoutPersistenceMutex.withLock {
                val id = requireNotNull(expected.workoutHistoryId)
                check(database === persistenceDatabase && currentWorkoutHistory?.id == id)
                require(!expected.skipped && data::class == expected.setData::class && data != expected.setData)
                val (updated, rows) = database.withTransaction {
                    val history = requireNotNull(workoutHistoryDao.getWorkoutHistoryById(id))
                    check(history.isDone)
                    val before = setHistoryDao.getSetHistoriesByWorkoutHistoryIdOrdered(id)
                    check(before.single { it.id == expected.id } == expected)
                    val digest = com.gabstra.myworkoutassistant.shared.sync.CompletedHistoryDigest.of(
                        history, before, restHistoryDao.getByWorkoutHistoryId(id),
                        exerciseSessionProgressionDao.getByWorkoutHistoryId(id)
                    )
                    val changed = expected.copy(setData = data, version = expected.version + 1u)
                    val after = before.map { if (it.id == expected.id) changed else it }
                    setHistoryDao.update(changed)
                    workoutPersistenceCoordinator.applyCompletionCorrection(id, before, after)
                    val revised = history.copy(version = history.version + 1u)
                    workoutHistoryDao.update(revised)
                    recordBase(id, digest)
                    revised to after
                }
                executedSetStore.replaceAll(rows)
                withContext(dispatchers.main) { currentWorkoutHistory = updated }
                rows
            }
        }
    }

    private val activeSessionHydrationTrigger = AtomicReference<SessionHydrationTrigger?>(null)
    private val _isSessionHydrationInFlight = MutableStateFlow(false)
    val isSessionHydrationInFlightFlow = _isSessionHydrationInFlight.asStateFlow()
    private val workoutPersistenceCoordinator by lazy {
        WorkoutPersistenceCoordinator(
            executedSetStore = executedSetStore,
            executedRestStore = executedRestStore,
            workoutHistoryDao = { workoutHistoryDao },
            setHistoryDao = { setHistoryDao },
            restHistoryDao = { restHistoryDao },
            exerciseInfoDao = { exerciseInfoDao },
            exerciseSessionProgressionDao = { exerciseSessionProgressionDao },
            workoutStoreRepository = { workoutStoreRepository },
            workoutRecordDao = { workoutRecordDao },
            journalCompletionForSync = { activeSessionOwnerDevice() == SessionOwnerDevice.WEAR },
            runInTransaction = { block ->
                persistenceDatabase?.withTransaction { block() } ?: block()
            }
        )
    }
    private val workoutRecordService by lazy {
        WorkoutRecordService(
            workoutRecordDao = { workoutRecordDao },
            workoutHistoryDao = { workoutHistoryDao }
        )
    }
    private val workoutRefreshService = WorkoutRefreshService()
    private val workoutResumptionService = WorkoutResumptionService()
    private val workoutSessionLifecycleService by lazy {
        WorkoutSessionLifecycleService(
            executedSetStore = executedSetStore,
            executedRestStore = executedRestStore,
            setHistoryDao = { setHistoryDao },
            restHistoryDao = { restHistoryDao },
            workoutHistoryDao = { workoutHistoryDao }
        )
    }
    private val workoutSessionOrchestrator = WorkoutSessionOrchestrator()
    private val workoutTimerRestoreService = WorkoutTimerRestoreService()
    private val workoutSetStateFactory = WorkoutSetStateFactory()
    private val workoutSetPreparationService = WorkoutSetPreparationService()
    private val workoutSupersetAssemblyService = WorkoutSupersetAssemblyService()
    private val workoutProgressionService by lazy {
        WorkoutProgressionService(
            exerciseInfoDao = { exerciseInfoDao },
            setHistoryDao = { setHistoryDao },
            workoutHistoryDao = { workoutHistoryDao },
            exerciseSessionProgressionDao = { exerciseSessionProgressionDao },
            workoutStoreProvider = { workoutStore }
        )
    }

    /**
     * Synchronously flush timer state to database.
     * Should be called on app lifecycle events (onPause/onStop) to ensure timer state is persisted.
     * This prevents loss of timer progress when app is closed mid-timer.
     */
    suspend fun flushTimerState() {
        // Capture on main and queue behind earlier saves, just like a normal transition.
        withContext(dispatchers.main) { enqueueHistorySnapshot() }.join()
    }

    private val _keepScreenOn = mutableStateOf(false)
    val keepScreenOn: State<Boolean> = _keepScreenOn

    private val _dimmedScreenBrightness = mutableFloatStateOf(0.15f)
    val dimmedScreenBrightness: State<Float> = _dimmedScreenBrightness

    private val _currentScreenDimmingState = mutableStateOf(false)

    val currentScreenDimmingState: State<Boolean> = _currentScreenDimmingState
    private val _lightScreenUp = Channel<Unit>(Channel.BUFFERED)
    val lightScreenUp = _lightScreenUp.receiveAsFlow()

    private val _enableDimming = mutableStateOf(false)
    val enableDimming: State<Boolean> = _enableDimming

    /**
     * Whether app-level dimming ([KeepOn]) may run. Recomputed in [rebuildScreenState] and
     * [refreshEnableDimmingState] (Wear app overrides [rebuildScreenState] without super).
     * For any state that owns an exercise (Set, calibration/auto-regulation selection), an
     * exercise with [Exercise.keepScreenOn] true disables dimming regardless of the stale
     * [_currentScreenDimmingState] value.
     */
    private fun computeEnableDimming(): Boolean {
        val ws = _workoutState.value
        val exerciseDrivingDimming = dimmingExerciseIdFor(ws)?.let { exercisesById[it] }
        if (exerciseDrivingDimming?.keepScreenOn == true) {
            return false
        }
        return !_isPaused.value && _currentScreenDimmingState.value && !_keepScreenOn.value
    }

    /** Subclasses that fully override [rebuildScreenState] must call this so [enableDimming] stays correct. */
    protected fun refreshEnableDimmingState() {
        _enableDimming.value = computeEnableDimming()
    }

    /**
     * Returns the keep-screen-on default for the current exercise when in a Set state.
     * For non-set states, returns null because there is no single exercise driving behavior.
     */
    fun currentExerciseKeepOnDefault(): Boolean? {
        val state = workoutState.value
        return when (state) {
            is WorkoutState.Set -> {
                val exercise = exercisesById[state.exerciseId] ?: return null
                exercise.keepScreenOn
            }
            else -> null
        }
    }

    /**
     * Returns the effective keep-screen-on behavior for the current Set state, combining
     * the exercise default with the per-workout override flag. For non-set states this
     * returns null and callers should reason based on state type instead.
     *
     * This does not change dimming logic (which still uses enableDimming); it exists
     * purely to help UIs explain what is happening.
     */
    fun effectiveKeepOnForCurrentState(): Boolean? {
        val exerciseDefault = currentExerciseKeepOnDefault() ?: return null
        return exerciseDefault || keepScreenOn.value
    }

    fun toggleKeepScreenOn() {
        _keepScreenOn.value = !_keepScreenOn.value
        rebuildScreenState()
    }

    fun setDimmedScreenBrightness(brightness: Float) {
        _dimmedScreenBrightness.floatValue = brightness.coerceIn(0.05f, 0.50f)
    }

    fun setDimming(shouldDim: Boolean) {
        if (_currentScreenDimmingState.value != shouldDim) {
            _currentScreenDimmingState.value = shouldDim
            rebuildScreenState()
        }
    }

    fun lightScreenUp() {
        launchMain {
            _lightScreenUp.send(Unit)
        }
    }

    /**
     * Exercise whose [Exercise.keepScreenOn] flag governs dimming for [state].
     *
     * Calibration and auto-regulation selection screens represent the same exercise as the
     * surrounding set entry, so they must honour the same flag as a plain [WorkoutState.Set].
     * [WorkoutState.Rest] keeps its existing behaviour (always dimmable) and other states have
     * no owning exercise, so they return null.
     */
    private fun dimmingExerciseIdFor(state: WorkoutState): UUID? = when (state) {
        is WorkoutState.Set,
        is WorkoutState.CalibrationLoadSelection,
        is WorkoutState.CalibrationRIRSelection,
        is WorkoutState.AutoRegulationRIRSelection -> state.exerciseIdOrNull()
        else -> null
    }

    fun reEvaluateDimmingForCurrentState() {
        val currentState = workoutState.value
        val newDimming = when (currentState) {
            is WorkoutState.Set,
            is WorkoutState.CalibrationLoadSelection,
            is WorkoutState.CalibrationRIRSelection,
            is WorkoutState.AutoRegulationRIRSelection -> {
                // If the exercise mapping is unavailable, keep the current value instead of
                // crashing; every screen in this state will resolve the exercise anyway.
                val exercise = dimmingExerciseIdFor(currentState)?.let { exercisesById[it] } ?: return
                !exercise.keepScreenOn
            }
            is WorkoutState.Rest -> true
            else -> return
        }
        if (_currentScreenDimmingState.value != newDimming) {
            _currentScreenDimmingState.value = newDimming
            rebuildScreenState()
        }
    }

    var workoutStore by mutableStateOf(
        WorkoutStore(
            workouts = emptyList(),
            birthDateYear = 0,
            weightKg = 0.0,
            equipments = emptyList(),
            workoutPlans = emptyList(),
            progressionPercentageAmount = 0.0,
            measuredMaxHeartRate = null,
            restingHeartRate = null,
        )
    )

    var lastSessionWorkout by mutableStateOf<Workout?>(null)

    fun getEquipmentById(id: UUID): WeightLoadedEquipment? {
        // Capture workoutStore value to avoid race conditions with state access
        val currentWorkoutStore = workoutStore
        return currentWorkoutStore.equipments.find { it.id == id }
    }

    fun getAccessoryEquipmentById(id: UUID): AccessoryEquipment? {
        // Capture workoutStore value to avoid race conditions with state access
        val currentWorkoutStore = workoutStore
        return currentWorkoutStore.accessoryEquipments.find { it.id == id }
    }

    fun getLinkedSupportName(id: UUID): String? {
        return getAccessoryEquipmentById(id)?.name ?: getEquipmentById(id)?.name
    }

    private val _isPaused = mutableStateOf(false) // Private mutable state
    open val isPaused: State<Boolean> = _isPaused // read-only State access

    // Timer service for managing workout timers independently of composable lifecycle
    val workoutTimerService = WorkoutTimerService(
        viewModelScope = CoroutineScope(viewModelScope.coroutineContext + exceptionContext()),
        onTimerProgressChanged = { rebuildScreenState(); updateTimedExerciseCues() }
    )

    private val timedCueTracker = com.gabstra.myworkoutassistant.shared.workout.TimedExerciseCueTracker()
    private val _timedCueEvent = MutableStateFlow<com.gabstra.myworkoutassistant.shared.workout.TimedExerciseCueEvent?>(null)
    val timedCueEvent = _timedCueEvent.asStateFlow()
    private var timedCueEventSequence = 0L

    private fun updateTimedExerciseCues() {
        if (_isPaused.value || _sessionPhase.value != WorkoutSessionPhase.ACTIVE) return
        val state = _workoutState.value as? WorkoutState.Set ?: return
        val started = state.startTime ?: return
        if (exercisesById[state.exerciseId]?.exerciseType == ExerciseType.RUNNING) return
        val elapsed = when (val data = state.currentSetData) {
            is TimedDurationSetData -> (data.startTimer - data.endTimer).coerceAtLeast(0)
            is EnduranceSetData -> data.endTimer.coerceAtLeast(0)
            else -> return
        }
        deliverTimedCues(state, started, elapsed.toLong())
    }

    /** Running uses its own active clock, independent of GPS and the set timer service. */
    fun updateRunningCues(setId: UUID, startedAtRealtime: Long, elapsedMillis: Long) {
        if (_isPaused.value || _sessionPhase.value != WorkoutSessionPhase.ACTIVE) return
        val state = _workoutState.value as? WorkoutState.Set ?: return
        if (state.set.id != setId || exercisesById[state.exerciseId]?.exerciseType != ExerciseType.RUNNING) return
        deliverTimedCues(state, startedAtRealtime, elapsedMillis)
    }

    private fun deliverTimedCues(state: WorkoutState.Set, started: Any, elapsedMillis: Long) {
        val cues = exercisesById[state.exerciseId]?.timedCues.orEmpty()
        if (cues.isEmpty()) return
        val due = timedCueTracker.advance(state.set.id to started, elapsedMillis, cues)
        if (due.isNotEmpty()) {
            _timedCueEvent.value = com.gabstra.myworkoutassistant.shared.workout.TimedExerciseCueEvent(
                ++timedCueEventSequence, due.joinToString("\n") { it.text }, android.os.SystemClock.elapsedRealtime()
            )
        }
    }

    fun consumeTimedCue(id: Long): String? {
        val event = _timedCueEvent.value?.takeIf { it.id == id } ?: return null
        _timedCueEvent.value = null
        return event.text.takeIf { android.os.SystemClock.elapsedRealtime() - event.emittedAtElapsedMillis <= 10_000L }
    }

    // Superset container timer (time cap or round cadence) currently registered, if any.
    private var activeSupersetTimerId: UUID? = null

    // True while advancePastSuperset force-advances out of a container (cap expiry);
    // the AMRAP round loop must not intercept those transitions.
    private var isAdvancingPastSuperset = false

    // Session-only, position-inside-cycle member permutation for MEMBER-cadence
    // supersets (empty = stored order), plus the slot the active block is on.
    private val supersetRotationOrders = mutableMapOf<UUID, List<Int>>()
    private var cadenceSlotCursor: Int = -1

    data class SupersetTimerInfo(
        val supersetId: UUID,
        val isCadence: Boolean,
        val totalRounds: UInt?,
        val cadenceMode: SupersetCadenceMode? = null
    )

    private val _activeSupersetTimer = MutableStateFlow<SupersetTimerInfo?>(null)
    val activeSupersetTimer: StateFlow<SupersetTimerInfo?> = _activeSupersetTimer.asStateFlow()

    private var supersetCueHook: (() -> Unit)? = null

    /** Haptics are UI-scoped, so the screen that owns them wires the cap/round cue here. */
    fun setSupersetCueHook(hook: (() -> Unit)?) {
        supersetCueHook = hook
    }

    private val supersetCapCallbacks = WorkoutTimerService.TimerCallbacks(
        onTimerEnd = {
            val supersetId = activeSupersetTimerId ?: return@TimerCallbacks
            onSupersetCapExpired(supersetId)
        },
        onTimerEnabled = {},
        onTimerDisabled = {}
    )

    private val supersetCadenceCallbacks = WorkoutTimerService.TimerCallbacks(
        onTimerEnd = {
            val supersetId = activeSupersetTimerId ?: return@TimerCallbacks
            onSupersetRoundBoundary(supersetId)
        },
        onTimerEnabled = {},
        onTimerDisabled = {}
    )

    /**
     * (Re)aligns the superset container timer (time cap / round cadence) with the
     * current state's container. Called after every current-state change.
     */
    private fun syncSupersetTimers() {
        val machine = stateMachine ?: return
        val containerSupersetId = machine.getCurrentSupersetContainer()?.supersetId

        if (activeSupersetTimerId != null && activeSupersetTimerId != containerSupersetId) {
            workoutTimerService.unregisterTimer(activeSupersetTimerId!!)
            activeSupersetTimerId = null
            cadenceSlotCursor = -1
            _activeSupersetTimer.value = null
        }

        if (containerSupersetId == null || containerSupersetId == activeSupersetTimerId) return

        val superset = getSupersetById(containerSupersetId) ?: return

        when {
            superset.timeCapSeconds != null && superset.timeCapSeconds > 0 -> {
                activeSupersetTimerId = containerSupersetId
                cadenceSlotCursor = -1
                _activeSupersetTimer.value = SupersetTimerInfo(
                    supersetId = containerSupersetId,
                    isCadence = false,
                    totalRounds = null
                )
                workoutTimerService.registerSupersetCapTimer(
                    supersetId = containerSupersetId,
                    capSeconds = superset.timeCapSeconds,
                    callbacks = supersetCapCallbacks
                )
            }
            superset.roundDurationSeconds != null && superset.roundDurationSeconds > 0 -> {
                activeSupersetTimerId = containerSupersetId
                _activeSupersetTimer.value = SupersetTimerInfo(
                    supersetId = containerSupersetId,
                    isCadence = true,
                    totalRounds = machine.getStatesForSuperset(containerSupersetId)
                        .mapNotNull { roundOfSupersetState(it) }
                        .maxOrNull(),
                    cadenceMode = superset.cadenceMode
                )
                // Resume-safe: the boundary after this one targets the next slot.
                cadenceSlotCursor = machine.findSupersetSlotOfIndex(
                    containerSupersetId,
                    machine.currentIndex,
                    rotationOrderOf(containerSupersetId)
                ) ?: -1
                workoutTimerService.registerSupersetCadenceTimer(
                    supersetId = containerSupersetId,
                    roundDurationSeconds = superset.roundDurationSeconds,
                    callbacks = supersetCadenceCallbacks
                )
            }
        }
    }

    private fun getSupersetById(supersetId: UUID): Superset? =
        selectedWorkout.value.workoutComponents
            .filterIsInstance<Superset>()
            .firstOrNull { it.id == supersetId }

    private fun rotationOrderOf(supersetId: UUID): List<Int> =
        supersetRotationOrders[supersetId] ?: emptyList()

    /**
     * Session-scoped start member for a rotating (MEMBER) cadence block: keeps the
     * stored order of the remaining members behind [memberIndex]. Jumps the block to
     * its first slot; ignored once the block has a logged set, so a mid-block switch
     * cannot reorder work already done.
     */
    fun setSupersetStartMember(supersetId: UUID, memberIndex: Int) {
        stopActiveTimerForCurrentState()
        val superset = getSupersetById(supersetId) ?: return
        if (superset.cadenceMode != SupersetCadenceMode.MEMBER) return
        val memberCount = superset.exercises.size
        if (memberCount == 0 || hasLoggedSetInSuperset(supersetId)) return
        val start = ((memberIndex % memberCount) + memberCount) % memberCount
        setSupersetRotationOrder(supersetId, listOf(start) + (0 until memberCount).filter { it != start })
    }

    /**
     * Session-scoped member order for a rotating (MEMBER) cadence block.
     * [order] must be a permutation of the member indexes; ignored once the block
     * has a logged set.
     */
    fun setSupersetRotationOrder(supersetId: UUID, order: List<Int>) {
        stopActiveTimerForCurrentState()
        val machine = stateMachine ?: return
        val superset = getSupersetById(supersetId) ?: return
        if (superset.cadenceMode != SupersetCadenceMode.MEMBER) return
        val memberCount = superset.exercises.size
        val isPermutation = order.size == memberCount &&
            order.all { it in 0 until memberCount } &&
            order.toSet().size == memberCount
        if (!isPermutation || hasLoggedSetInSuperset(supersetId)) return
        val target = machine.findSupersetSetIndexForSlot(supersetId, 0, order) ?: return
        supersetRotationOrders[supersetId] = order
        cadenceSlotCursor = 0
        workoutTimerService.unregisterAllExcept(setOf(supersetId))
        stateMachine = machine.withCurrentIndex(target)
        updateStateFlowsFromMachine()
    }

    fun getSupersetRotationOrder(supersetId: UUID): List<Int> = rotationOrderOf(supersetId)

    /**
     * Whether the athlete can still choose the rotation start: inside a MEMBER
     * cadence block's first slot with nothing logged yet.
     */
    fun canChooseSupersetStartMember(): Boolean {
        val machine = stateMachine ?: return false
        val supersetId = machine.getCurrentSupersetContainer()?.supersetId ?: return false
        val superset = getSupersetById(supersetId) ?: return false
        if (superset.cadenceMode != SupersetCadenceMode.MEMBER) return false
        if (hasLoggedSetInSuperset(supersetId)) return false
        return machine.findSupersetSlotOfIndex(
            supersetId, machine.currentIndex, rotationOrderOf(supersetId)
        ) == 0
    }

    private fun hasLoggedSetInSuperset(supersetId: UUID): Boolean =
        executedSetStore.executedSets.value.any { it.supersetId == supersetId }

    /**
     * The 1-based round of the current state inside its superset container, when one applies.
     */
    fun getCurrentSupersetRound(): UInt? {
        val machine = stateMachine ?: return null
        machine.getCurrentSupersetContainer() ?: return null
        return roundOfSupersetState(machine.currentState)
    }

    /**
     * Id of the superset container holding the current state, when one applies.
     */
    fun getCurrentSupersetId(): UUID? {
        return stateMachine?.getCurrentSupersetContainer()?.supersetId
    }

    private fun roundOfSupersetState(state: WorkoutState): UInt? = when (state) {
        is WorkoutState.Set -> state.supersetRound
        is WorkoutState.Rest -> state.order
        else -> null
    }

    /**
     * Time-cap expiry: hard-cut past the block (confirmed semantics). The interrupted
     * set is left unexecuted; advancing through goToNextState reuses the platform
     * overrides (active set timer stop, phone sync) and completes naturally when the
     * block is the last component.
     */
    open fun onSupersetCapExpired(supersetId: UUID) {
        supersetCueHook?.invoke()
        advancePastSuperset(supersetId)
    }

    /**
     * Round-cadence boundary: cue + jump to the first state of the next round; when
     * no further round exists, leave the block. Skipped sets stay unexecuted.
     */
    open fun onSupersetRoundBoundary(supersetId: UUID) {
        supersetCueHook?.invoke()
        val machine = stateMachine ?: return
        if (getSupersetById(supersetId)?.cadenceMode == SupersetCadenceMode.MEMBER) {
            onSupersetSlotBoundary(machine, supersetId)
            return
        }
        val currentRound = roundOfSupersetState(machine.currentState) ?: return
        val nextRoundIndex = machine.findSupersetRoundStartIndex(supersetId, currentRound + 1u)
        if (nextRoundIndex == null) {
            advancePastSuperset(supersetId)
            return
        }
        if (machine.currentIndex != nextRoundIndex) {
            // A forced round change invalidates any live per-set timers of skipped states.
            workoutTimerService.unregisterAllExcept(setOf(supersetId))
            stateMachine = machine.withCurrentIndex(nextRoundIndex)
            updateStateFlowsFromMachine()
        }
    }

    /**
     * Rotating EMOM boundary: advance exactly one member slot (A@1', B@2', C@3').
     * Never moves backwards, so an athlete who already advanced keeps their place.
     */
    private fun onSupersetSlotBoundary(machine: WorkoutStateMachine, supersetId: UUID) {
        val order = rotationOrderOf(supersetId)
        val cursor = cadenceSlotCursor.takeIf { it >= 0 }
            ?: machine.findSupersetSlotOfIndex(supersetId, machine.currentIndex, order)
            ?: return
        val nextSlot = cursor + 1
        val target = machine.findSupersetSetIndexForSlot(supersetId, nextSlot, order)
        cadenceSlotCursor = if (target == null) -1 else nextSlot
        if (target == null) {
            advancePastSuperset(supersetId)
            return
        }
        // Slot comparison, not flat index: a shuffled order makes the rotation wrap
        // backwards. Already at/past the target slot means the athlete moved on.
        val currentSlot = machine.findSupersetSlotOfIndex(supersetId, machine.currentIndex, order) ?: -1
        if (currentSlot < nextSlot) {
            workoutTimerService.unregisterAllExcept(setOf(supersetId))
            stateMachine = machine.withCurrentIndex(target)
            updateStateFlowsFromMachine()
        }
    }

    private fun advancePastSuperset(supersetId: UUID) {
        workoutTimerService.unregisterAllExcept(setOf(supersetId))
        // The stale cap-timer info is still published while we walk out of the
        // container; suppress the AMRAP loop so the forced advance cuts through.
        isAdvancingPastSuperset = true
        try {
            var guard = 0
            while (guard++ < 1000) {
                val machine = stateMachine ?: return
                val range = machine.getSupersetFlatRange(supersetId) ?: return
                if (machine.currentIndex < range.first || machine.currentIndex >= range.second) return
                if (_workoutState.value is WorkoutState.Completed) return
                goToNextState()
            }
        } finally {
            isAdvancingPastSuperset = false
        }
    }

    private fun setWorkoutPaused(paused: Boolean) {
        _isPaused.value = paused
        workoutTimerService.setWorkoutPaused(paused)
    }

    fun pauseWorkout() {
        structuredSessionCalories.breakRun()
        resetCyclingPowerSegment()
        setWorkoutPaused(true)
        rebuildScreenState()
    }

    fun resumeWorkout() {
        setWorkoutPaused(false)
        if (stateMachine != null) updateStateFlowsFromMachine()
        rebuildScreenState()
    }

    open fun finishPreparedResume() {
        if (isSessionHydrationInFlight()) return
        if (stateMachine != null) {
            updateStateFlowsFromMachine()
            reEvaluateDimmingForCurrentState()
            return
        }
        enterResumingPhase()
        resumeWorkout()
        reEvaluateDimmingForCurrentState()
    }

    /**
     * Guards delayed UI actions from stale Preparing compositions. Recovery can replace the
     * active screen state before an outgoing Preparing screen finishes its timers/animations.
     */
    fun isCurrentPreparingState(expectedState: WorkoutState.Preparing): Boolean {
        val phase = _sessionPhase.value
        // Value comparison: rebuildScreenState() de-duplicates structurally, so a newer, equal
        // Preparing instance may never reach the screen while _workoutState holds it.
        return (phase == WorkoutSessionPhase.PREPARING || phase == WorkoutSessionPhase.READY) &&
            _workoutState.value == expectedState
    }

    private val _workouts = MutableStateFlow<List<Workout>>(emptyList())
    val workouts = _workouts.asStateFlow()

    private var _userAge = mutableIntStateOf(0)
    val userAge: State<Int> = _userAge

    private var _bodyWeight = mutableDoubleStateOf(0.0)
    val bodyWeight: State<Double> = _bodyWeight

    // Latest HR sample seen during a workout (fed by the UI's HR polling); 0 until
    // the first beat arrives. Backs the live calorie estimate on timed sets.
    private var _latestHeartRateBpm = mutableIntStateOf(0)
    val latestHeartRateBpm: State<Int> = _latestHeartRateBpm

    // Live per-set calorie estimate: an integral of past HR samples accumulated
    // by [LiveCalorieAccumulator] while a set runs, so the value shown on the
    // timer screens never falls back mid-set.
    private val structuredSessionCalories = StructuredSessionCalories()
    private val _structuredSessionCaloriesKcal = mutableIntStateOf(0)
    val structuredSessionCaloriesKcal: State<Int> = _structuredSessionCaloriesKcal
    private val liveCalorieAccumulator = LiveCalorieAccumulator()
    private val liveCalorieFreshness = LiveCalorieFreshness()
    private var latestHeartRateSampleMillis: Long? = null
    private var _liveCaloriesKcal = mutableIntStateOf(0)
    val liveCaloriesKcal: State<Int> = _liveCaloriesKcal
    // Burn rate readout for the kcal/min label: an EMA over recent HR samples so
    // a single beat-to-beat wobble does not make the number jump.
    private var _liveCaloriesPerMinute = mutableIntStateOf(0)
    val liveCaloriesPerMinute: State<Int> = _liveCaloriesPerMinute
    private var liveCaloriesPerMinuteEma = 0.0
    private var liveCaloriesPerMinuteHasSample = false

    // Plate recalculation debouncer and state
    private val plateRecalculationDebouncer = PlateRecalculationDebouncer(viewModelScope, debounceDelayMs = 400L)
    private var lastPlateRecalculationWeight: Double? = null
    private val _isPlateRecalculationInProgress = MutableStateFlow(false)
    val isPlateRecalculationInProgress = _isPlateRecalculationInProgress.asStateFlow()

    private var _backupProgress = mutableFloatStateOf(0f)
    val backupProgress: State<Float> = _backupProgress
    private var _backupSyncPhase = mutableStateOf(SyncPhase.CONNECTING)
    val backupSyncPhase: State<SyncPhase> = _backupSyncPhase
    private var _backupSyncProfileName = mutableStateOf<String?>(null)
    val backupSyncProfileName: State<String?> = _backupSyncProfileName
    @Volatile
    private var backupSyncTransactionId: String? = null

    private val backupPhaseDisplay = StagedPhaseDisplay(
        scope = viewModelScope,
        locallyAnnouncedPhase = SyncPhase.TRANSFERRING,
        gateDevice = SyncUiGateDevice.WEAR,
        gateMetadata = {
            SyncUiGateMetadata(
                transactionId = backupSyncTransactionId,
                profileName = _backupSyncProfileName.value,
            )
        },
    )

    private var _selectedWorkoutId = mutableStateOf<UUID?>(null)
    val selectedWorkoutId: State<UUID?> get() = _selectedWorkoutId

    // A follow-up transfer may start before the preceding staged phase is visible.
    // Keep ticks with their owner, not whichever label happens to be on screen.
    private class BackupTransfer(var progress: Float = 0f)
    private var incomingTransfer = BackupTransfer()
    private var displayedTransfer = incomingTransfer

    fun setBackupProgress(progress: Float) {
        incomingTransfer.progress = progress
        if (incomingTransfer !== displayedTransfer) return
        if (_backupProgress.floatValue == progress) return
        _backupProgress.floatValue = progress
        if (_backupSyncPhase.value == SyncPhase.TRANSFERRING) {
            backupPhaseDisplay.onUiUpdated()
        }
    }

    /**
     * Requests a sync phase together with the profile identity of the transaction that owns it.
     *
     * The phase can be published later than this call (staged minimum hold and debug gate), so
     * the name is applied in the same publication step as the phase instead of being written
     * eagerly. That keeps the rendered stage and its profile label coherent even when a previous
     * profile is still on screen or when a follow-up profile was already announced.
     */
    fun setBackupSyncPhase(
        phase: SyncPhase,
        profileName: String? = null,
        transactionId: String? = backupSyncTransactionId,
    ) {
        val displayProfileName = profileName?.takeIf { it.isNotBlank() }
        // Capture the owning transaction at request time; a later event may already name a
        // different transaction before this staged publication actually runs.
        val publicationMetadata = SyncUiGateMetadata(
            transactionId = transactionId?.takeIf { it.isNotBlank() },
            profileName = displayProfileName,
        )
        // Hold each phase on screen (measured from the last UI update) so fast syncs
        // don't skip visible steps or cut the 100% progress ring short.
        val transfer = incomingTransfer
        backupPhaseDisplay.show(phase, _backupSyncPhase.value, publicationMetadata) { shownPhase ->
            displayedTransfer = transfer
            _backupProgress.floatValue = transfer.progress
            Log.d(
                "SyncUiPhase",
                "displayed $shownPhase (requested $phase) profile=${displayProfileName ?: "-"}"
            )
            _backupSyncProfileName.value = displayProfileName
            _backupSyncPhase.value = shownPhase
        }
    }

    fun setBackupSyncProfileName(profileName: String?) {
        _backupSyncProfileName.value = profileName?.takeIf { it.isNotBlank() }
    }

    /**
     * Drops any queued/staged sync presentation and returns the loader to its idle baseline.
     * Used when a sync is failed or abandoned, so a late publication from the previous attempt
     * cannot relabel idle UI with a stale profile.
     */
    fun resetBackupSyncPresentation() {
        backupPhaseDisplay.cancel()
        _backupSyncProfileName.value = null
        backupSyncTransactionId = null
        incomingTransfer = BackupTransfer()
        displayedTransfer = incomingTransfer
        _backupProgress.floatValue = 0f
        _backupSyncPhase.value = SyncPhase.CONNECTING
    }

    /** Bind incoming progress and staged UI records to this transfer. */
    fun setBackupSyncTransactionId(transactionId: String?) {
        val next = transactionId?.takeIf { it.isNotBlank() }
        if (next != backupSyncTransactionId) incomingTransfer = BackupTransfer()
        backupSyncTransactionId = next
    }

    val allWorkoutStates: List<WorkoutState>
        get() = stateMachine?.allStates ?: emptyList()

    fun getExternalHeartRateConfig(source: HeartRateSource): ExternalHeartRateConfig? =
        workoutStore.findExternalHeartRateConfig(source)

    fun resetWorkoutStore() {
        updateWorkoutStore(
            WorkoutStore(
                workouts = emptyList(),
                birthDateYear = 0,
                weightKg = 0.0,
                equipments = emptyList(),
                workoutPlans = emptyList(),
                progressionPercentageAmount = 0.0,
                measuredMaxHeartRate = null,
                restingHeartRate = null,
            )
        )
    }

    fun updateWorkoutStore(newWorkoutStore: WorkoutStore) {
        val normalized = RecurringWorkoutAuthoring.normalizePrescriptions(newWorkoutStore)
        workoutStore = normalized
        _workouts.value = normalized.workouts.filter { it.enabled && it.isActive }
        val currentYear = Calendar.getInstance().get(Calendar.YEAR)
        _userAge.intValue = currentYear - newWorkoutStore.birthDateYear
        _bodyWeight.doubleValue = newWorkoutStore.weightKg
        rebuildScreenState()
    }

    private fun shouldRehydrateSessionAfterExternalSync(
        recordState: WorkoutRecordService.WorkoutRecordState,
        hadActiveSession: Boolean
    ): Boolean {
        return recordState.hasWorkoutRecord &&
            stateMachine == null &&
            currentWorkoutHistory == null &&
            hadActiveSession &&
            !isSessionHydrationInFlight() &&
            _sessionPhase.value != WorkoutSessionPhase.ACTIVE &&
            recordState.workoutRecord?.ownerDeviceOrDefault() == activeSessionOwnerDevice()
    }

    protected open fun requestSessionRehydrationAfterExternalSync() {
        launchSessionHydration(SessionHydrationTrigger.SYNC_REHYDRATE) {
            val outcome = resumeWorkoutFromRecordInternal {
                resumeLastState()
            }
            if (outcome == SessionResumeOutcome.NOT_RESUMED) {
                // The sync replaced the active template with one the execution boundary rejects.
                // Reuse the same recovery-data-preserving rejection state as an explicit resume,
                // then let the platform leave the now session-less workout screen.
                onSessionRehydrationRejected(_workoutStartBlocker.value)
            }
        }
    }

    /**
     * Invoked when an external-sync rehydration is rejected at the execution boundary. The shared
     * rejection already reset the session to READY and preserved the persisted record/checkpoint;
     * platforms override this to clear stale in-progress flags and navigate away.
     */
    protected open suspend fun onSessionRehydrationRejected(blocker: WorkoutStartBlocker?) = Unit

    suspend fun applyExternalSyncWorkoutStore(newWorkoutStore: WorkoutStore) {
        val selectedWorkoutIdSnapshot = _selectedWorkoutId.value
        val selectedWorkoutSnapshot = _selectedWorkout.value
        val previousState = _workoutState.value
        val previousMachine = stateMachine
        val previousActiveHistoryId = currentWorkoutHistory?.id ?: _workoutRecord?.workoutHistoryId
        val refreshRequest = previousMachine?.let { machine ->
            workoutRefreshService.createRefreshRequest(
                isRefreshing = _isRefreshing.value,
                currentState = previousState,
                oldHistory = machine.history
            )
        }
        val hadActiveSession =
            stateMachine != null ||
                _hasWorkoutRecord.value ||
                _sessionPhase.value == WorkoutSessionPhase.ACTIVE

        updateWorkoutStore(newWorkoutStore)

        val syncedSelectedWorkout = newWorkoutStore.workouts.firstOrNull { workout ->
            selectedWorkoutIdSnapshot != null && workout.id == selectedWorkoutIdSnapshot
        } ?: newWorkoutStore.workouts.firstOrNull { workout ->
            workout.globalId == selectedWorkoutSnapshot.globalId && workout.isActive
        } ?: run {
            rebuildScreenState()
            return
        }

        _selectedWorkout.value = syncedSelectedWorkout
        _selectedWorkoutId.value = syncedSelectedWorkout.id
        initializeExercisesMaps(syncedSelectedWorkout)

        val recordState = workoutRecordService.resolveWorkoutRecord(syncedSelectedWorkout.id)
        _workoutRecord = recordState.workoutRecord
        _hasWorkoutRecord.value = recordState.hasWorkoutRecord
        _workoutResumeInfo.value = recordState.workoutRecord?.let { workoutRecord ->
            resolveWorkoutResumeInfo(
                workout = syncedSelectedWorkout,
                workoutRecord = workoutRecord
            )
        }

        if (shouldRehydrateSessionAfterExternalSync(recordState, hadActiveSession)) {
            requestSessionRehydrationAfterExternalSync()
            return
        }

        if (hadActiveSession && previousState !is WorkoutState.Completed) {
            hydrateSelectedWorkoutTemplateForSession()
            if (previousMachine != null && refreshRequest != null) {
                val currentSetState = previousState as? WorkoutState.Set
                val preservedSetData = currentSetState?.currentSetData?.let(::copySetData)
                val preservedPreviousSetData = currentSetState?.previousSetData?.let(::copySetData)
                val preservedStartTime = currentSetState?.startTime
                val preservedSkipped = currentSetState?.skipped

                val workoutSequence = generateWorkoutStates()
                val executedSetsHistorySnapshot = executedSetStore.executedSets.value
                val refreshedSequence = applyExecutedSetDataToSequence(
                    workoutSequence,
                    executedSetsHistorySnapshot
                )
                if (refreshedSequence.isEmpty()) {
                    Log.w(TAG, "Skipping active-session refresh: workout has no executable states")
                } else {
                    val initialMachine = initializeStateMachine(refreshedSequence, 0)
                    populateNextStateForRest(initialMachine)

                    val targetIndex = workoutRefreshService.findTargetIndex(
                        allStates = initialMachine.allStates,
                        request = refreshRequest
                    )
                    val repositionIndex = if (targetIndex >= 0) {
                        targetIndex
                    } else {
                        previousMachine.currentIndex.coerceIn(0, initialMachine.allStates.lastIndex)
                    }

                    var rebuiltMachine = initializeStateMachine(refreshedSequence, repositionIndex)
                    populateNextStateForRest(rebuiltMachine)

                    val rebuiltCurrentSet = rebuiltMachine.currentState as? WorkoutState.Set
                    if (currentSetState != null &&
                        rebuiltCurrentSet != null &&
                        rebuiltCurrentSet.exerciseId == currentSetState.exerciseId &&
                        rebuiltCurrentSet.set.id == currentSetState.set.id
                    ) {
                        val refreshedCurrentSet = rebuiltCurrentSet.copy(
                            previousSetData = preservedPreviousSetData ?: rebuiltCurrentSet.previousSetData
                        )
                        refreshedCurrentSet.currentSetData =
                            preservedSetData ?: refreshedCurrentSet.currentSetData
                        refreshedCurrentSet.startTime = preservedStartTime
                        refreshedCurrentSet.skipped = preservedSkipped ?: refreshedCurrentSet.skipped
                        rebuiltMachine = rebuiltMachine.updateCurrentState(refreshedCurrentSet)
                    }

                    stateMachine = rebuiltMachine
                    populateNextStateSets()
                    updateStateFlowsFromMachine()
                }
            }

            val refreshedHistory = previousActiveHistoryId?.let { historyId ->
                workoutHistoryDao.getWorkoutHistoryById(historyId)
            }

            if (refreshedHistory?.isDone == true) {
                currentWorkoutHistory = refreshedHistory
                stateMachine = null
                setStates.clear()
                weightsByEquipment.clear()
                setWorkoutPaused(false)
                _sessionPhase.value = WorkoutSessionPhase.COMPLETED
                _nextWorkoutState.value = null

                val completedStart = startWorkoutTime ?: refreshedHistory.knownStartTimeOrNull()
                val knownDurationSeconds = refreshedHistory.knownDurationSecondsOrNull()
                if (completedStart != null && knownDurationSeconds != null) {
                    val completedState = WorkoutState.Completed(completedStart)
                    completedState.endWorkoutTime =
                        completedStart.plusSeconds(knownDurationSeconds.toLong())
                    applyDerivedSignalTransition(_workoutState.value, completedState)
                    _workoutState.value = completedState
                }
            }
        }

        rebuildScreenState()
    }

    fun initExerciseHistoryDao(context: Context) {
        val db = AppDatabase.getDatabase(context)
        setHistoryDao = db.setHistoryDao()
    }

    fun initRestHistoryDao(context: Context) {
        val db = AppDatabase.getDatabase(context)
        restHistoryDao = db.restHistoryDao()
    }

    fun initWorkoutHistoryDao(context: Context) {
        val db = AppDatabase.getDatabase(context)
        workoutHistoryDao = db.workoutHistoryDao()
        persistenceDatabase = db
    }

    fun initWorkoutScheduleDao(context: Context) {
        val db = AppDatabase.getDatabase(context)
        workoutScheduleDao = db.workoutScheduleDao()
    }

    fun initWorkoutRecordDao(context: Context) {
        val db = AppDatabase.getDatabase(context)
        workoutRecordDao = db.workoutRecordDao()
    }

    fun initExerciseInfoDao(context: Context) {
        val db = AppDatabase.getDatabase(context)
        exerciseInfoDao = db.exerciseInfoDao()
    }

    fun initExerciseSessionProgressionDao(context: Context) {
        val db = AppDatabase.getDatabase(context)
        exerciseSessionProgressionDao = db.exerciseSessionProgressionDao()
    }

    fun initWorkoutStoreRepository(workoutStoreRepository: WorkoutStoreRepository) {
        this.workoutStoreRepository = workoutStoreRepository
    }

    private val _selectedWorkout = mutableStateOf(
        Workout(
            UUID.randomUUID(),
            "",
            "",
            listOf(),
            0,
            true,
            creationDate = LocalDate.now(),
            type = 0,
            globalId = UUID.randomUUID()
        )
    )
    val selectedWorkout: State<Workout> get() = _selectedWorkout

    protected lateinit var workoutRecordDao: WorkoutRecordDao

    protected lateinit var workoutHistoryDao: WorkoutHistoryDao

    protected lateinit var workoutScheduleDao: WorkoutScheduleDao

    protected lateinit var setHistoryDao: SetHistoryDao

    protected lateinit var restHistoryDao: RestHistoryDao

    internal lateinit var exerciseInfoDao: ExerciseInfoDao

    /** Protected accessor for subclasses in other modules (e.g. wearos AppViewModel). */
    protected fun getExerciseInfoDao(): ExerciseInfoDao = exerciseInfoDao

    protected lateinit var exerciseSessionProgressionDao: ExerciseSessionProgressionDao

    protected lateinit var workoutStoreRepository: WorkoutStoreRepository

    private val _workoutState =
        MutableStateFlow<WorkoutState>(WorkoutState.Preparing(dataLoaded = false))
    val workoutState = _workoutState.asStateFlow()
    private val _sessionPhase = MutableStateFlow(WorkoutSessionPhase.PREPARING)
    val sessionPhase = _sessionPhase.asStateFlow()

    /**
     * Single source of truth for "we are in calibration" and where the calibration set lives.
     * Set when current state is CalibrationLoadSelection, Set(isCalibrationSet), or CalibrationRIRSelection; cleared otherwise.
     */
    private val _calibrationContext = MutableStateFlow<CalibrationContext?>(null)
    val calibrationContext = _calibrationContext.asStateFlow()

    private val _nextWorkoutState =
        MutableStateFlow<WorkoutState?>(null)
    val nextWorkoutState = _nextWorkoutState.asStateFlow()

    /**
     * Read-only access to executed sets history for external consumers.
     * Returns an immutable snapshot of the current state.
     */
    val executedSetsHistory: List<SetHistory>
        get() = executedSetStore.executedSets.value

    /**
     * StateFlow for observing executed sets history changes.
     * Use this in composables that need to react to changes.
     */
    val executedSetsHistoryFlow = executedSetStore.executedSets

    protected val heartStreams: MutableMap<HeartRateSource, ConcurrentLinkedQueue<Int>> =
        ConcurrentHashMap()

    /** Beat-to-beat intervals per tick for each source, index-aligned with its beat stream. */
    protected val ibiStreams: MutableMap<HeartRateSource, ConcurrentLinkedQueue<List<Int>>> =
        ConcurrentHashMap()

    /**
     * Per-sample offsets in milliseconds from the session's timeline anchor, index-aligned with
     * each source's beat stream. Without these a stream can only be interpreted as "one sample
     * per second", which is false for straps that push faster or slower than 1 Hz.
     */
    protected val heartStreamTimes: MutableMap<HeartRateSource, ConcurrentLinkedQueue<Long>> =
        ConcurrentHashMap()

    /** Monotonic anchor for [heartStreamTimes]; null until the first sample of a session. */
    private var hrTimelineAnchorNanos: Long? = null
    /** Wall clock matching offset zero, persisted so absolute times survive reloads. */
    private var hrTimelineStartEpochMs: Long? = null

    /** The stream that drives the live display, zones, calories and HRV. */
    private var pendingHrSourceRestore: HeartRateSource? = null
    private val _activeHeartRateSource = MutableStateFlow(HeartRateSource.WATCH_SENSOR)
    val activeHeartRateSource: StateFlow<HeartRateSource> = _activeHeartRateSource.asStateFlow()

    /** Sources that produced at least one sample this session, in display order. */
    private val _availableHeartRateSources =
        MutableStateFlow(listOf(HeartRateSource.WATCH_SENSOR))
    val availableHeartRateSources: StateFlow<List<HeartRateSource>> =
        _availableHeartRateSources.asStateFlow()

    // --- Derived recovery signals ---

    // IBI beats accumulated only while the session is in a Rest state. Cleared at
    // the start of each rest window; the final window value is folded into the
    // per-workout means below when the rest ends.
    private val restIbiBuffer: ConcurrentLinkedQueue<Int> = ConcurrentLinkedQueue()
    /** Last IBI list folded in; the chart polls the same sample every second. */
    private var lastRestIbiSample: List<Int>? = null
    private var motionStill = true
    private val completedRestRmssdMs: CopyOnWriteArrayList<Double> = CopyOnWriteArrayList()
    private val completedRestSdnnMs: CopyOnWriteArrayList<Double> = CopyOnWriteArrayList()

    private var _restHrvRmssdMs = mutableStateOf<Double?>(null)
    val restHrvRmssdMs: State<Double?> = _restHrvRmssdMs
    private var _restHrvSdnnMs = mutableStateOf<Double?>(null)
    val restHrvSdnnMs: State<Double?> = _restHrvSdnnMs



    /**
     * State machine managing workout state progression.
     * Replaces manual queue/history management.
     */
    internal var stateMachine: WorkoutStateMachine? = null

    /**
     * Read-only access to workout state history for external consumers.
     * Returns an immutable snapshot of the current history.
     */
    val workoutStateHistory: List<WorkoutState>
        get() = stateMachine?.history ?: emptyList()

    private val _isHistoryEmpty = MutableStateFlow<Boolean>(true)
    val isHistoryEmpty = _isHistoryEmpty.asStateFlow()

    private val _completionPushCompleted = MutableStateFlow(false)
    val completionPushCompleted: StateFlow<Boolean> = _completionPushCompleted.asStateFlow()

    /**
     * Session-keyed single-flight state for the completion persistence push. Completion
     * screens observe this instead of inferring "saved" from a callback or a raw row.
     */
    private val completionPushTracker = CompletionPushTracker()
    val completionPushState: StateFlow<CompletionPushState> get() = completionPushTracker.state

    /** Database used to run the completion finalization in one transaction when available. */
    private var persistenceDatabase: AppDatabase? = null
    private var pendingCompletionEndReason: WorkoutSessionEndReason =
        WorkoutSessionEndReason.COMPLETED

    /**
     * Real end time of the session being completed. The final set requests its completion
     * push just before `goToNextState` publishes [WorkoutState.Completed], so the request
     * captures the end time itself; every retry reuses it instead of the current time.
     */
    private var completionEndTime: LocalDateTime? = null

    internal val setStates: LinkedList<WorkoutState.Set> = LinkedList()

    val latestSetHistoriesByExerciseId: MutableMap<UUID, List<SetHistory>> = mutableMapOf()

    /**
     * Initializes the state machine from the hierarchical workout sequence.
     * The machine navigates only flattened in-sequence states; Preparing/Completed stay outside the machine.
     */
    /**
     * Applies executed set data to states in the sequence.
     */
    private fun applyExecutedSetDataToSequence(
        sequence: List<WorkoutStateSequenceItem>,
        executedSetsHistorySnapshot: List<SetHistory>
    ): List<WorkoutStateSequenceItem> {
        return WorkoutStateEditor.applyExecutedSetDataToSequence(
            sequence = sequence,
            executedSetsHistorySnapshot = executedSetsHistorySnapshot
        )
    }

    private fun initializeStateMachine(sequence: List<WorkoutStateSequenceItem>, startIndex: Int = 0): WorkoutStateMachine {
        val finalSequence = sequence

        // Calculate adjusted startIndex
        val finalAllStates = finalSequence.flatMap { item ->
            when (item) {
                is WorkoutStateSequenceItem.Container -> {
                    when (val container = item.container) {
                        is WorkoutStateContainer.ExerciseState -> WorkoutStateSequenceOps.flattenExerciseContainer(container)
                        is WorkoutStateContainer.SupersetState -> container.childStates
                    }
                }
                is WorkoutStateSequenceItem.RestBetweenExercises -> listOf(item.rest)
            }
        }

        require(finalAllStates.isNotEmpty()) {
            "Cannot initialize a workout state machine without executable states"
        }
        val adjustedStartIndex = startIndex.coerceIn(0, finalAllStates.size - 1)
        
        return WorkoutStateMachine.fromSequence(finalSequence, { LocalDateTime.now() }, adjustedStartIndex)
    }

    /**
     * Updates the state flows from the current state machine.
     * Also updates [calibrationContext] from the current state so UI and apply logic can use it without scanning.
     */
    internal fun updateStateFlowsFromMachine(activateSession: Boolean = true) {
        val machine = stateMachine
        if (machine != null) {
            val previousState = _workoutState.value
            val newState = machine.currentState
            if (previousState !== newState) resetCyclingPowerSegment()
            applyDerivedSignalTransition(previousState, newState)
            _workoutState.value = newState
            _nextWorkoutState.value = machine.upcomingNext
            _isHistoryEmpty.value = machine.isHistoryEmpty
            if (activateSession) {
                _sessionPhase.value = WorkoutSessionPhase.ACTIVE
            }
            _calibrationContext.value = calibrationContextFromState(machine)
            syncSupersetTimers()
            if (activateSession) persistPhoneSessionPosition()
        } else {
            _calibrationContext.value = null
        }
        rebuildScreenState()
    }

    /**
     * Keeps the rest-HRV buffers in step with workout-state transitions: a rest
     * start opens a fresh IBI window, and leaving a rest folds its final value
     * into the per-workout completed-window means.
     */
    private fun applyDerivedSignalTransition(previousState: WorkoutState, newState: WorkoutState) {
        if (newState is WorkoutState.Rest && previousState !is WorkoutState.Rest) {
            restIbiBuffer.clear()
            lastRestIbiSample = null
            _restHrvRmssdMs.value = null
            _restHrvSdnnMs.value = null
        } else if (previousState is WorkoutState.Rest && newState !is WorkoutState.Rest) {
            _restHrvRmssdMs.value?.let { completedRestRmssdMs.add(it) }
            _restHrvSdnnMs.value?.let { completedRestSdnnMs.add(it) }
            restIbiBuffer.clear()
            lastRestIbiSample = null
            _restHrvRmssdMs.value = null
            _restHrvSdnnMs.value = null
        }
    }

    /**
     * Derives calibration context from the current state machine state.
     * Called from [updateStateFlowsFromMachine]; also used when inserting CalibrationRIRSelection to set execution index.
     */
    private fun calibrationContextFromState(machine: WorkoutStateMachine): CalibrationContext? {
        val state = machine.currentState
        val stateExerciseId = WorkoutStateQueries.stateExerciseId(state)
        val stateSetId = WorkoutStateQueries.stateSetId(state)
        val directContext = when (state) {
            is WorkoutState.CalibrationLoadSelection -> CalibrationContext(
                exerciseId = stateExerciseId ?: return null,
                calibrationSetId = stateSetId ?: return null,
                phase = CalibrationPhase.LOAD_SELECTION,
                calibrationSetExecutionStateIndex = null
            )
            is WorkoutState.Set -> if (state.isCalibrationSet) {
                CalibrationContext(
                    exerciseId = stateExerciseId ?: return null,
                    calibrationSetId = stateSetId ?: return null,
                    phase = CalibrationPhase.EXECUTING,
                    calibrationSetExecutionStateIndex = machine.currentIndex
                )
            } else null
            is WorkoutState.CalibrationRIRSelection -> CalibrationContext(
                exerciseId = stateExerciseId ?: return null,
                calibrationSetId = stateSetId ?: return null,
                phase = CalibrationPhase.RIR_SELECTION,
                calibrationSetExecutionStateIndex = machine.currentIndex - 1
            )
            else -> null
        }
        if (directContext != null) return directContext

        val position = machine.getContainerAndChildIndex(machine.currentIndex) as? ContainerPosition.Exercise
            ?: return null
        val container = machine.getCurrentExerciseContainer() ?: return null
        val currentChildItem = container.childItems.getOrNull(position.childItemIndex) ?: return null

        val calibrationExecutionIndex = machine.allStates.indexOfFirst {
            it is WorkoutState.Set &&
                it.isCalibrationSet &&
                WorkoutStateQueries.stateExerciseId(it) == container.exerciseId
        }.takeIf { it >= 0 }

        val calibrationSetId = machine.allStates
            .filterIsInstance<WorkoutState.Set>()
            .firstOrNull {
                it.isCalibrationSet && WorkoutStateQueries.stateExerciseId(it) == container.exerciseId
            }?.set?.id ?: stateSetId

        if (calibrationSetId == null) return null

        return when (currentChildItem) {
            is ExerciseChildItem.LoadSelectionBlock -> CalibrationContext(
                exerciseId = container.exerciseId,
                calibrationSetId = calibrationSetId,
                phase = CalibrationPhase.LOAD_SELECTION,
                calibrationSetExecutionStateIndex = calibrationExecutionIndex
            )
            else -> null
        }
    }

    /**
     * Clears calibration context. Call when calibration is finished (e.g. after applyCalibrationRIR) or when navigating away.
     */
    internal fun clearCalibrationContext() {
        _calibrationContext.value = null
    }

    /** Current calibration context value for use in applyCalibrationRIR and other extensions. */
    internal fun getCalibrationContextValue(): CalibrationContext? = _calibrationContext.value

    protected fun enterPreparingPhase() {
        _sessionPhase.value = WorkoutSessionPhase.PREPARING
        _workoutState.value = WorkoutState.Preparing(dataLoaded = false)
        _nextWorkoutState.value = null
    }

    protected fun enterResumingPhase() {
        _sessionPhase.value = WorkoutSessionPhase.RESUMING
        _workoutState.value = WorkoutState.Preparing(dataLoaded = true)
        _nextWorkoutState.value = null
    }

    protected fun markSessionReady() {
        _sessionPhase.value = WorkoutSessionPhase.READY
        _workoutState.value = WorkoutState.Preparing(dataLoaded = true)
    }

    protected fun markPreparingDataLoaded() {
        _sessionPhase.value = WorkoutSessionPhase.PREPARING
        _workoutState.value = WorkoutState.Preparing(dataLoaded = true)
    }

    fun isSessionHydrationInFlight(): Boolean =
        activeSessionHydrationTrigger.get() != null

    protected fun launchSessionHydration(
        trigger: SessionHydrationTrigger,
        block: suspend () -> Unit
    ) {
        if (!activeSessionHydrationTrigger.compareAndSet(null, trigger)) {
            Log.d(
                TAG,
                "Skipping session hydration trigger=$trigger because ${activeSessionHydrationTrigger.get()} is already active"
            )
            return
        }

        _isSessionHydrationInFlight.value = true
        launchMain {
            try {
                block()
            } finally {
                activeSessionHydrationTrigger.compareAndSet(trigger, null)
                _isSessionHydrationInFlight.value = false
            }
        }
    }

    /**
     * Rebuilds the WorkoutScreenState from current ViewModel fields.
     * Call this whenever any UI-observable field changes.
     * Only emits if the new state differs from the current state to prevent unnecessary recompositions.
     */
    protected open fun rebuildScreenState() {
        refreshEnableDimmingState()
        val newState = WorkoutScreenState(
            workoutState = _workoutState.value,
            sessionPhase = _sessionPhase.value,
            nextWorkoutState = _nextWorkoutState.value,
            selectedWorkout = _selectedWorkout.value,
            isPaused = _isPaused.value,
            hasWorkoutRecord = _hasWorkoutRecord.value,
            isRefreshing = _isRefreshing.value,
            isCustomDialogOpen = _isCustomDialogOpen.value,
            enableWorkoutNotificationFlow = _enableWorkoutNotificationFlow.value,
            userAge = _userAge.intValue,
            measuredMaxHeartRate = workoutStore.measuredMaxHeartRate,
            restingHeartRate = workoutStore.restingHeartRate,
            userFemale = workoutStore.sex,
            userVo2MaxMlKgMin = workoutStore.estimatedVo2MaxMlKgMin,
            startWorkoutTime = startWorkoutTime,
            enableDimming = _enableDimming.value,
            keepScreenOn = _keepScreenOn.value,
            currentScreenDimmingState = _currentScreenDimmingState.value,
            headerDisplayMode = 0, // Default for base WorkoutViewModel, overridden in AppViewModel
            hrDisplayMode = 0, // Default for base WorkoutViewModel, overridden in AppViewModel
        )
        
        // Only emit if state actually changed
        if (_screenState.value != newState) {
            _screenState.value = newState
        }
    }

    protected fun setRefreshing(isRefreshing: Boolean) {
        if (_isRefreshing.value == isRefreshing) return
        _isRefreshing.value = isRefreshing
        rebuildScreenState()
    }

    private data class SetKey(val exerciseId: UUID, val setId: UUID)
    private val latestSetHistoryMap: MutableMap<SetKey, SetHistory> = mutableMapOf()

    protected val weightsByEquipment: MutableMap<UUID, kotlin.collections.Set<Double>> =
        mutableMapOf()

    // Cache for available totals (getWeightsCombinationsNoExtra results) per equipment ID
    private val availableTotalsCache: MutableMap<UUID, kotlin.collections.Set<Double>> =
        mutableMapOf()

    fun getWeightByEquipment(equipment: WeightLoadedEquipment?): kotlin.collections.Set<Double> {
        if (equipment == null) return emptySet()
        return weightsByEquipment.getOrPut(equipment.id) {
            equipment.getWeightsCombinations()
        }
    }

    internal fun getCachedAvailableTotals(equipment: WeightLoadedEquipment): kotlin.collections.Set<Double> {
        return availableTotalsCache.getOrPut(equipment.id) {
            equipment.getWeightsCombinationsNoExtra()
        }
    }

    val exerciseProgressionByExerciseId: MutableMap<UUID, Pair<DoubleProgressionHelper.Plan, ProgressionState>> =
        mutableMapOf()

    val plateauReasonByExerciseId: MutableMap<UUID, PlateauReason?> =
        mutableMapOf()

    protected var currentWorkoutHistory by mutableStateOf<WorkoutHistory?>(null)
    private val pendingRunningResults = linkedMapOf<String, RunningResult>()

    var startWorkoutTime by mutableStateOf<LocalDateTime?>(null)

    var exercisesById by mutableStateOf<Map<UUID, Exercise>>(emptyMap())
    var supersetIdByExerciseId by mutableStateOf<Map<UUID, UUID>>(emptyMap())
    var exercisesBySupersetId by mutableStateOf<Map<UUID, List<Exercise>>>(emptyMap())

    fun initializeExercisesMaps(selectedWorkout: Workout?) {
        if (selectedWorkout == null) return
        val orderedExercises = mutableListOf<Exercise>()

        selectedWorkout.workoutComponents.forEach { component ->
            when (component) {
                is Exercise -> orderedExercises.add(component)
                is Superset -> orderedExercises.addAll(component.exercises)
                is Rest -> Unit
            }
        }

        exercisesById = orderedExercises.associateBy { it.id }

        supersetIdByExerciseId = selectedWorkout.workoutComponents
            .filterIsInstance<Superset>()
            .flatMap { superset ->
                superset.exercises.map { it.id to superset.id }
            }.toMap()

        exercisesBySupersetId = selectedWorkout.workoutComponents
            .filterIsInstance<Superset>()
            .associate { superset ->
                superset.id to superset.exercises
            }
    }

    val setsByExerciseId: Map<UUID, List<WorkoutState.Set>>
        get() = allWorkoutStates
            .filterIsInstance<WorkoutState.Set>()
            .groupBy { it.exerciseId }
            .mapValues { (_, sets) ->
                sets.distinctBy { it.set.id }
            }

    protected var _workoutRecord by mutableStateOf<WorkoutRecord?>(null)
    protected var pendingResumeWorkoutHistoryId: UUID? = null

    private val _isRefreshing = MutableStateFlow<Boolean>(false)
    val isRefreshing = _isRefreshing.asStateFlow()

    private val _hasWorkoutRecord = MutableStateFlow<Boolean>(false)
    val hasWorkoutRecord = _hasWorkoutRecord.asStateFlow()

    private val _workoutResumeInfo = MutableStateFlow<WorkoutResumeInfo?>(null)
    val workoutResumeInfo = _workoutResumeInfo.asStateFlow()

    private val _isCheckingWorkoutRecord = MutableStateFlow<Boolean>(false)
    val isCheckingWorkoutRecord = _isCheckingWorkoutRecord.asStateFlow()

    private val _hasExercises = MutableStateFlow<Boolean>(false)
    val hasExercises = _hasExercises.asStateFlow()

    private val _workoutStartBlocker = MutableStateFlow<WorkoutStartBlocker?>(null)

    /** Non-null when the last start/resume attempt was rejected at the execution boundary. */
    val workoutStartBlocker: StateFlow<WorkoutStartBlocker?> = _workoutStartBlocker.asStateFlow()

    private val _isCustomDialogOpen = MutableStateFlow<Boolean>(false)

    open val isCustomDialogOpen = _isCustomDialogOpen.asStateFlow()

    private val _enableWorkoutNotificationFlow = MutableStateFlow<String?>(null)
    val enableWorkoutNotificationFlow = _enableWorkoutNotificationFlow.asStateFlow()

    protected val _screenState = MutableStateFlow<WorkoutScreenState>(WorkoutScreenState.initial())
    val screenState = _screenState.asStateFlow()

    fun triggerWorkoutNotification() {
        _enableWorkoutNotificationFlow.value = System.currentTimeMillis().toString()
        rebuildScreenState()
    }

    // Setter method to open dialog
    fun openCustomDialog() {
        _isCustomDialogOpen.value = true
        rebuildScreenState()
    }

    // Setter method to close dialog
    fun closeCustomDialog() {
        _isCustomDialogOpen.value = false
        rebuildScreenState()
    }

    /**
     * [_workouts] lists enabled+active templates only; DB-driven recovery may reference any template
     * still present in [workoutStore]. Session resume must resolve from both.
     */
    private fun resolveWorkoutTemplateForSession(workoutId: UUID?): Workout? {
        if (workoutId == null) return null
        val storeSnapshot = workoutStore
        return workoutSessionOrchestrator.selectWorkout(_workouts.value, workoutId)
            ?: workoutSessionOrchestrator.selectWorkout(storeSnapshot.workouts, workoutId)
    }

    fun setSelectedWorkoutId(workoutId: UUID) {
        val workout = resolveWorkoutTemplateForSession(workoutId)

        pendingResumeWorkoutHistoryId = null
        _selectedWorkoutId.value = workoutId
        _workoutResumeInfo.value = null

        if (workout == null) {
            Log.w(TAG, "Workout not found for id: $workoutId")
            _hasExercises.value = false
            _hasWorkoutRecord.value = false
            _workoutResumeInfo.value = null
            _isCheckingWorkoutRecord.value = false
            exercisesById = emptyMap()
            supersetIdByExerciseId = emptyMap()
            exercisesBySupersetId = emptyMap()
            rebuildScreenState()
            return
        }

        _hasExercises.value = workout.workoutComponents.filter { it.enabled }.isNotEmpty()

        initializeExercisesMaps(workout)
        getWorkoutRecord(workout)
    }

    /**
     * Re-resolves the workout record for the currently selected workout.
     * Useful after external sync applies DB changes while user stays on selection/detail flow.
     */
    fun refreshSelectedWorkoutRecord() {
        val selectedWorkoutId = _selectedWorkoutId.value ?: return
        val workout = resolveWorkoutTemplateForSession(selectedWorkoutId) ?: return
        _hasExercises.value = workout.workoutComponents.filter { it.enabled }.isNotEmpty()
        initializeExercisesMaps(workout)
        getWorkoutRecord(workout)
    }

    /**
     * Prepares to resume an incomplete workout by setting the selected workout and history id.
     * Call [resumeWorkoutFromRecord] after navigation to start the workout at the correct state.
     */
    open fun prepareResumeWorkout(workoutId: UUID, workoutHistoryId: UUID) {
        _selectedWorkoutId.value = workoutId
        val workout = resolveWorkoutTemplateForSession(workoutId) ?: return
        _selectedWorkout.value = workout
        _hasExercises.value = workout.workoutComponents.filter { it.enabled }.isNotEmpty()
        initializeExercisesMaps(workout)
        getWorkoutRecord(workout)
        pendingResumeWorkoutHistoryId = workoutHistoryId
        _enableWorkoutNotificationFlow.value = null
        rebuildScreenState()
    }

    fun resetAll() {
        workoutTimerService.unregisterAll()
        val database = checkNotNull(persistenceDatabase)
        val repository = workoutStoreRepository
        launchMain {
            CompletionSyncMutex.mutex.withLock {
                resetWorkoutStore()
                val cleared = workoutStore
                withContext(dispatchers.io) {
                    repository.saveWorkoutStore(cleared)
                    database.withTransaction {
                        database.workoutHistoryDao().apply {
                            deleteAll()
                            clearCompletionJournal()
                            clearCompletionRecovery()
                        }
                        database.setHistoryDao().deleteAll()
                        database.restHistoryDao().deleteAll()
                        database.exerciseInfoDao().deleteAll()
                        database.workoutRecordDao().deleteAll()
                        database.workoutScheduleDao().deleteAll()
                    }
                }
            }
        }
    }

    protected open fun getWorkoutRecord(workout: Workout) {
        _isCheckingWorkoutRecord.value = true
        launchMain {
            val (recordState, resumeInfo) = withContext(dispatchers.io) {
                val resolvedRecordState = workoutRecordService.resolveWorkoutRecord(workout.id)
                val resolvedResumeInfo = resolvedRecordState.workoutRecord?.let { record ->
                    resolveWorkoutResumeInfo(workout = workout, workoutRecord = record)
                }
                resolvedRecordState to resolvedResumeInfo
            }
            _workoutRecord = recordState.workoutRecord
            _hasWorkoutRecord.value = recordState.hasWorkoutRecord
            _workoutResumeInfo.value = resumeInfo
            _isCheckingWorkoutRecord.value = false
            rebuildScreenState()
        }
    }

    fun upsertWorkoutRecord(
        exerciseId: UUID,
        setIndex: UInt,
        lastKnownSessionStateOverride: String? = null
    ) {
        val selectedWorkoutIdSnapshot = selectedWorkout.value.id
        val workoutHistoryIdSnapshot = currentWorkoutHistory?.id
        val existingRecordSnapshot = _workoutRecord
        val ownerDevice = activeSessionOwnerDevice()
        val lastKnownSessionState =
            lastKnownSessionStateOverride ?: workoutState.value::class.simpleName
        launchIO {
            var updatedRecord: WorkoutRecord? = null
            workoutRecordMutex.withLock {
                updatedRecord = workoutRecordService.upsertWorkoutRecord(
                    existingRecord = existingRecordSnapshot,
                    workoutId = selectedWorkoutIdSnapshot,
                    workoutHistoryId = workoutHistoryIdSnapshot,
                    exerciseId = exerciseId,
                    setIndex = setIndex,
                    ownerDevice = ownerDevice,
                    lastActiveSyncAt = LocalDateTime.now(),
                    lastKnownSessionState = lastKnownSessionState,
                )
            }

            withContext(dispatchers.main) {
                if (updatedRecord != null) {
                    _workoutRecord = updatedRecord
                    _hasWorkoutRecord.value = true
                    _workoutResumeInfo.value = WorkoutResumeInfo(
                        exerciseName = exercisesById[exerciseId]?.name,
                        setLabel = resolveWorkoutResumeSetLabel(exercisesById[exerciseId]?.sets, setIndex),
                        startedAt = currentWorkoutHistory?.knownStartTimeOrNull(),
                        sessionStatus = when (ownerDevice) {
                            SessionOwnerDevice.PHONE -> WorkoutSessionStatus.IN_PROGRESS_ON_PHONE
                            SessionOwnerDevice.WEAR -> {
                                if (lastKnownSessionState == WATCH_SESSION_STATE_RETURNED_HOME) {
                                    WorkoutSessionStatus.STOPPED_ON_WEAR
                                } else {
                                    WorkoutSessionStatus.IN_PROGRESS_ON_WEAR
                                }
                            }
                        },
                        lastActiveSyncAt = updatedRecord.lastActiveSyncAt,
                    )
                }
                rebuildScreenState()
            }
        }
    }

    protected suspend fun upsertWorkoutRecordNow(
        exerciseId: UUID,
        setIndex: UInt,
        lastKnownSessionStateOverride: String? = null
    ): WorkoutRecord? {
        val selectedWorkoutIdSnapshot = selectedWorkout.value.id
        val workoutHistoryIdSnapshot = currentWorkoutHistory?.id
        val existingRecordSnapshot = _workoutRecord
        val ownerDevice = activeSessionOwnerDevice()
        val lastKnownSessionState =
            lastKnownSessionStateOverride ?: workoutState.value::class.simpleName

        val updatedRecord = workoutRecordMutex.withLock {
            workoutRecordService.upsertWorkoutRecord(
                existingRecord = existingRecordSnapshot,
                workoutId = selectedWorkoutIdSnapshot,
                workoutHistoryId = workoutHistoryIdSnapshot,
                exerciseId = exerciseId,
                setIndex = setIndex,
                ownerDevice = ownerDevice,
                lastActiveSyncAt = LocalDateTime.now(),
                lastKnownSessionState = lastKnownSessionState,
            )
        }

        if (updatedRecord != null) {
            _workoutRecord = updatedRecord
            _hasWorkoutRecord.value = true
            _workoutResumeInfo.value = WorkoutResumeInfo(
                exerciseName = exercisesById[exerciseId]?.name,
                setLabel = resolveWorkoutResumeSetLabel(exercisesById[exerciseId]?.sets, setIndex),
                startedAt = currentWorkoutHistory?.knownStartTimeOrNull(),
                sessionStatus = when (ownerDevice) {
                    SessionOwnerDevice.PHONE -> WorkoutSessionStatus.IN_PROGRESS_ON_PHONE
                    SessionOwnerDevice.WEAR -> {
                        if (lastKnownSessionState == WATCH_SESSION_STATE_RETURNED_HOME) {
                            WorkoutSessionStatus.STOPPED_ON_WEAR
                        } else {
                            WorkoutSessionStatus.IN_PROGRESS_ON_WEAR
                        }
                    }
                },
                lastActiveSyncAt = updatedRecord.lastActiveSyncAt,
            )
            rebuildScreenState()
        }

        return updatedRecord
    }

    /**
     * The phone has no checkpoint layer, so the workout record is what makes a left or killed
     * session resumable. Wear maintains its own record and is skipped here.
     */
    private fun persistPhoneSessionPosition() {
        if (activeSessionOwnerDevice() != SessionOwnerDevice.PHONE) return
        val historyId = currentWorkoutHistory?.takeIf { !it.isDone }?.id ?: return
        val workoutId = selectedWorkout.value.id
        val state = _workoutState.value
        val position: Pair<UUID, UInt> = when (state) {
            is WorkoutState.Set -> state.exerciseId to state.setIndex
            is WorkoutState.CalibrationLoadSelection -> state.exerciseId to state.setIndex
            is WorkoutState.CalibrationRIRSelection -> state.exerciseId to state.setIndex
            is WorkoutState.AutoRegulationRIRSelection -> state.exerciseId to state.setIndex
            is WorkoutState.Rest -> _workoutRecord?.let { (state.exerciseId ?: it.exerciseId) to it.setIndex }
                ?: return
            else -> return
        }
        launchIO {
            workoutRecordMutex.withLock {
                // A queued write must not leak into a session that replaced this one.
                if (currentWorkoutHistory?.id != historyId) return@withLock
                val updated = workoutRecordService.upsertWorkoutRecord(
                    existingRecord = _workoutRecord?.takeIf { it.workoutHistoryId == historyId },
                    workoutId = workoutId,
                    workoutHistoryId = historyId,
                    exerciseId = position.first,
                    setIndex = position.second,
                    ownerDevice = SessionOwnerDevice.PHONE,
                    lastActiveSyncAt = LocalDateTime.now(),
                    lastKnownSessionState = state::class.simpleName,
                ) ?: return@withLock
                withContext(dispatchers.main) {
                    _workoutRecord = updated
                    _hasWorkoutRecord.value = true
                    _workoutResumeInfo.value = WorkoutResumeInfo(
                        exerciseName = exercisesById[position.first]?.name,
                        setLabel = resolveWorkoutResumeSetLabel(exercisesById[position.first]?.sets, position.second),
                        startedAt = currentWorkoutHistory?.knownStartTimeOrNull(),
                        sessionStatus = WorkoutSessionStatus.IN_PROGRESS_ON_PHONE,
                        lastActiveSyncAt = updated.lastActiveSyncAt,
                    )
                }
            }
        }
    }

    fun deleteWorkoutRecord() {
        val recordIdToDelete = _workoutRecord?.id ?: return
        launchIO {
            workoutRecordMutex.withLock {
                workoutRecordService.deleteWorkoutRecord(recordIdToDelete)
            }

            withContext(dispatchers.main) {
                if (_workoutRecord?.id == recordIdToDelete) {
                    _workoutRecord = null
                    _hasWorkoutRecord.value = false
                    _workoutResumeInfo.value = null
                    rebuildScreenState()
                }
            }
        }
    }

    fun discardIncompleteWorkout() {
        val recordSnapshot = _workoutRecord ?: return
        launchIO {
            workoutRecordMutex.withLock {
                setHistoryDao.deleteByWorkoutHistoryId(recordSnapshot.workoutHistoryId)
                restHistoryDao.deleteByWorkoutHistoryId(recordSnapshot.workoutHistoryId)
                exerciseSessionProgressionDao.deleteByWorkoutHistoryId(recordSnapshot.workoutHistoryId)
                workoutRecordDao.deleteByWorkoutId(recordSnapshot.workoutId)
                workoutHistoryDao.deleteById(recordSnapshot.workoutHistoryId)
            }

            withContext(dispatchers.main) {
                if (_workoutRecord?.id == recordSnapshot.id) {
                    _workoutRecord = null
                    _hasWorkoutRecord.value = false
                    _workoutResumeInfo.value = null
                    rebuildScreenState()
                }
            }
        }
    }

    private suspend fun resolveWorkoutResumeInfo(
        workout: Workout,
        workoutRecord: WorkoutRecord
    ): WorkoutResumeInfo {
        val resumeExercise = exercisesById[workoutRecord.exerciseId]
            ?: workout.workoutComponents
                .flatMap { component ->
                    when (component) {
                        is Exercise -> listOf(component)
                        is Superset -> component.exercises
                        is Rest -> emptyList()
                    }
                }
                .firstOrNull { it.id == workoutRecord.exerciseId }
        val workoutHistory = workoutHistoryDao.getWorkoutHistoryById(workoutRecord.workoutHistoryId)
            ?: error("Workout history missing for active workout record")
        val sessionStatus = resolveWorkoutSessionStatus(workoutHistory, workoutRecord)

        return WorkoutResumeInfo(
            exerciseName = resumeExercise?.name,
            setLabel = resolveWorkoutResumeSetLabel(resumeExercise?.sets, workoutRecord.setIndex),
            startedAt = workoutHistory.knownStartTimeOrNull(),
            sessionStatus = sessionStatus,
            lastActiveSyncAt = workoutRecord.lastActiveSyncAt,
            motionCaptureEnabled = workoutRecord.motionCaptureEnabled,
        )
    }

    /**
     * Finds the resumption index for a workout.
     * 
     * Primary approach: Uses WorkoutRecord to find the exact state matching exerciseId and setIndex.
     * Fallback approach: If WorkoutRecord doesn't match, uses SetHistory to find the first incomplete set.
     * 
     * @param allWorkoutStates The list of all workout states
     * @param executedSetsHistorySnapshot The snapshot of executed set histories
     * @return Index and whether the stored [WorkoutRecord] matched the template (if any).
     */
    private fun findResumptionIndex(
        allWorkoutStates: List<WorkoutState>,
        executedSetsHistorySnapshot: List<SetHistory>
    ): ResumptionIndexResult {
        return workoutResumptionService.findResumptionIndex(
            allWorkoutStates = allWorkoutStates,
            executedSetsHistorySnapshot = executedSetsHistorySnapshot,
            workoutRecord = _workoutRecord,
            exercisesById = exercisesById
        )
    }

    /**
     * Shared "resume from record" flow: loads workout history, builds state machine at the
     * resumption index (from [pendingResumeWorkoutHistoryId] or workout record), then invokes [onEnd].
     * Platforms may override to add process-death recovery (checkpoint/snapshot) before calling [onEnd].
     *
     * When the execution boundary rejects the resume, [onEnd] is never invoked and [onRejected]
     * receives the blocker instead. Persisted history/record/checkpoint data is preserved.
     */
    open fun resumeWorkoutFromRecord(
        onEnd: suspend () -> Unit = {},
        onRejected: suspend (WorkoutStartBlocker?) -> Unit = {},
    ) {
        launchSessionHydration(SessionHydrationTrigger.EXPLICIT_RESUME) {
            val outcome = resumeWorkoutFromRecordInternal(onEnd)
            if (outcome == SessionResumeOutcome.NOT_RESUMED) {
                onRejected(_workoutStartBlocker.value)
            }
        }
    }

    /**
     * Clears any in-memory session that the rejected resume must not leave behind.
     *
     * Persisted recovery data (workout history, record and platform checkpoint) is deliberately
     * left untouched so the user can still edit, resume later or discard it: the record is kept
     * resolvable through [hasWorkoutRecord] and the execution lifecycle is reset to READY before
     * the single rebuild, so platform checkpoint persistence never sees the rejected template
     * paired with the previous session state.
     */
    private suspend fun rejectWorkoutResume(blocker: WorkoutStartBlocker?) {
        workoutTimerService.unregisterAll()
        resetWorkoutRuntimeState()
        pendingResumeWorkoutHistoryId = null
        _sessionPhase.value = WorkoutSessionPhase.READY
        _workoutState.value = WorkoutState.Preparing(dataLoaded = true)
        _nextWorkoutState.value = null
        _workoutStartBlocker.value = blocker
        restorePersistedResumeRecord()
        rebuildScreenState()
    }

    /**
     * Re-resolves the persisted record for the selected workout after a rejection so the detail
     * screens keep offering Resume/Discard instead of silently hiding the preserved record.
     */
    private suspend fun restorePersistedResumeRecord() {
        val selectedWorkout = _selectedWorkout.value
        val recordState = workoutRecordService.resolveWorkoutRecord(selectedWorkout.id)
        _workoutRecord = recordState.workoutRecord
        _hasWorkoutRecord.value = recordState.hasWorkoutRecord
        _workoutResumeInfo.value = recordState.workoutRecord?.let { record ->
            runCatching { resolveWorkoutResumeInfo(selectedWorkout, record) }.getOrNull()
        }
    }

    protected open suspend fun resumeWorkoutFromRecordInternal(
        onEnd: suspend () -> Unit = {},
    ): SessionResumeOutcome {
        return withContext(dispatchers.io) {
            _enableWorkoutNotificationFlow.value = null
            _currentScreenDimmingState.value = false

            // Never carry a previous session's machine into this attempt, even when the resume
            // is rejected before hydration starts.
            stateMachine = null
            setStates.clear()
            weightsByEquipment.clear()
            setWorkoutPaused(false)

            val resumeSelectedWorkout =
                resolveWorkoutTemplateForSession(_selectedWorkoutId.value)
                    ?: run {
                        Log.w(
                            TAG,
                            "resumeWorkoutFromRecord: no template for id=${_selectedWorkoutId.value} " +
                                "(disabled/inactive workouts are omitted from the picker list)"
                        )
                        rejectWorkoutResume(WorkoutStartBlocker.WorkoutUnavailable)
                        return@withContext SessionResumeOutcome.NOT_RESUMED
                    }
            val readiness = WorkoutStartReadinessEvaluator.evaluate(resumeSelectedWorkout)
            if (!readiness.isReady) {
                Log.e(
                    TAG,
                    "Refusing to resume workout '${resumeSelectedWorkout.name}': ${readiness.blocker}"
                )
                rejectWorkoutResume(readiness.blocker)
                return@withContext SessionResumeOutcome.NOT_RESUMED
            }
            if (resumeSelectedWorkout.usesExternalHeartRateDevice) {
                enterPreparingPhase()
            } else {
                enterResumingPhase()
            }
            _selectedWorkout.value = resumeSelectedWorkout
            initializeExercisesMaps(resumeSelectedWorkout)
            if (_workoutRecord == null) {
                val recordState = workoutRecordService.resolveWorkoutRecord(resumeSelectedWorkout.id)
                _workoutRecord = recordState.workoutRecord
                _workoutResumeInfo.value = recordState.workoutRecord?.let { record ->
                    resolveWorkoutResumeInfo(workout = resumeSelectedWorkout, workoutRecord = record)
                }
            } else {
                _workoutResumeInfo.value = resolveWorkoutResumeInfo(
                    workout = resumeSelectedWorkout,
                    workoutRecord = _workoutRecord!!
                )
            }
            rebuildScreenState()

            val resumeHistoryId = workoutSessionOrchestrator.resolveResumeHistoryId(
                pendingResumeWorkoutHistoryId = pendingResumeWorkoutHistoryId,
                workoutRecord = _workoutRecord
            )
            if (resumeHistoryId == null) {
                Log.w(
                    TAG,
                    "resumeWorkoutFromRecord: no history id (pendingResumeWorkoutHistoryId was null " +
                        "and no workout record)"
                )
                rejectWorkoutResume(null)
                return@withContext SessionResumeOutcome.NOT_RESUMED
            }

            _workoutRecord?.let { existingRecord ->
                workoutRecordMutex.withLock {
                    _workoutRecord = workoutRecordService.adoptWorkoutRecord(
                        existingRecord = existingRecord,
                        ownerDevice = activeSessionOwnerDevice(),
                        lastActiveSyncAt = LocalDateTime.now(),
                        lastKnownSessionState = "RESUMED"
                    )
                }
            }

            val resumeWorkoutHistory = workoutHistoryDao.getWorkoutHistoryById(resumeHistoryId)
            if (resumeWorkoutHistory == null) {
                Log.e(TAG, "Workout history $resumeHistoryId not found when resuming")
                rejectWorkoutResume(null)
                return@withContext SessionResumeOutcome.NOT_RESUMED
            }
            if (resumeWorkoutHistory.isDone ||
                resumeWorkoutHistory.origin == WorkoutHistoryOrigin.USER_IMPORTED
            ) {
                Log.w(
                    TAG,
                    "resumeWorkoutFromRecord: refusing to resume completed/imported history " +
                        "${resumeWorkoutHistory.id}"
                )
                rejectWorkoutResume(null)
                return@withContext SessionResumeOutcome.NOT_RESUMED
            }

            currentWorkoutHistory = resumeWorkoutHistory
            cyclingPowerSamples.clear()
            cyclingPowerSamples.addAll(resumeWorkoutHistory.cyclingPowerSamples)
            cyclingPowerDisplayAccumulator.reset()
            resumeWorkoutHistory.cyclingPowerSamples.forEach { cyclingPowerDisplayAccumulator.add(it) }
            restoreStructuredSessionCalories(resumeWorkoutHistory.id)
            pendingResumeWorkoutHistoryId = null
            _hasWorkoutRecord.value = true

            val resumedSource = HeartRateSource.fromName(currentWorkoutHistory!!.heartRateSource)
                ?: _activeHeartRateSource.value
            setActiveHrSource(resumedSource)
            // Per-source streams restore verbatim; the of-record columns stay authoritative for
            // the active source because older records have no stream map.
            currentWorkoutHistory!!.heartRateStreams.forEach { (name, beats) ->
                val source = HeartRateSource.fromName(name) ?: return@forEach
                if (source == resumedSource) return@forEach
                beatsFor(source).addAll(beats)
                // Older records carry no timestamps; fall back to a 1 Hz interpretation.
                val times = currentWorkoutHistory!!.heartRateStreamTimes[name]
                    ?: beats.indices.map { it * 1000L }
                timesFor(source).addAll(times)
            }
            val restoredActiveTimes =
                currentWorkoutHistory!!.heartRateStreamTimes[resumedSource.name]
            if (restoredActiveTimes != null) {
                timesFor(resumedSource).addAll(restoredActiveTimes)
            } else {
                val beats = currentWorkoutHistory!!.heartBeatRecords
                timesFor(resumedSource).addAll(beats.indices.map { it * 1000L })
            }
            hrTimelineStartEpochMs = currentWorkoutHistory!!.heartRateStreamsStartEpochMs
            resumeHrTimeline(
                heartStreamTimes.values.maxOfOrNull { queue -> queue.lastOrNull() ?: 0L } ?: 0L
            )
            beatsFor(resumedSource).addAll(currentWorkoutHistory!!.heartBeatRecords)
            val resumedIbis = ibisFor(resumedSource)
            resumedIbis.addAll(currentWorkoutHistory!!.ibiRecords)
            // Keep the two queues index-aligned; pre-IBI histories get empty entries.
            repeat((beatsFor(resumedSource).size - resumedIbis.size).coerceAtLeast(0)) {
                resumedIbis.add(emptyList())
            }
            val setHistories = setHistoryDao.getSetHistoriesByWorkoutHistoryId(currentWorkoutHistory!!.id)
            startWorkoutTime = workoutSessionOrchestrator.deriveStartWorkoutTimeFromCompletedSetHistories(setHistories)

            restoreExecutedSets()
            hydrateSelectedWorkoutTemplateForSession()
            val workoutSequence = generateWorkoutStates()

            val executedSetsHistorySnapshot = executedSetStore.executedSets.value
            val updatedSequence = applyExecutedSetDataToSequence(workoutSequence, executedSetsHistorySnapshot)
            if (updatedSequence.isEmpty()) {
                Log.e(TAG, "Refusing to resume workout '${resumeSelectedWorkout.name}': no executable states")
                rejectWorkoutResume(
                    WorkoutStartReadinessEvaluator.evaluate(resumeSelectedWorkout).blocker
                        ?: WorkoutStartBlocker.NoExecutableExercises
                )
                return@withContext SessionResumeOutcome.NOT_RESUMED
            }

            val resumptionComputation = workoutSessionOrchestrator.computeResumptionIndex(
                updatedSequence = updatedSequence,
                executedSetsHistorySnapshot = executedSetsHistorySnapshot,
                resolveIndex = ::findResumptionIndex
            )
            val resumptionResult = resumptionComputation.indexResult
            if (!resumptionResult.workoutRecordMatchedTemplate) {
                val coords = workoutResumptionService.exerciseIdAndOrderAtResumptionIndex(
                    resumptionComputation.filteredStates,
                    resumptionResult.index
                )
                if (coords != null) {
                    workoutRecordMutex.withLock {
                        _workoutRecord = workoutRecordService.upsertWorkoutRecord(
                            existingRecord = _workoutRecord,
                            workoutId = resumeSelectedWorkout.id,
                            workoutHistoryId = currentWorkoutHistory!!.id,
                            exerciseId = coords.first,
                            setIndex = coords.second,
                            ownerDevice = activeSessionOwnerDevice(),
                            lastActiveSyncAt = LocalDateTime.now(),
                            lastKnownSessionState = "RESUMED_RECONCILED"
                        )
                    }
                }
            }

            val machine = initializeStateMachine(updatedSequence, resumptionResult.index)
            populateNextStateForRest(machine)
            stateMachine = machine
            populateNextStateSets()
            // The resume is now committed to a new session. Clear any completion push identity
            // left by the workout that was active before this resume so its Running/Succeeded
            // state cannot block or bind this session's final save.
            resetCompletionTrackingForNewSession()
            markSessionReady()
            triggerWorkoutNotification()
            onEnd()
            SessionResumeOutcome.RESUMED
        }
    }

    fun getAllExerciseWorkoutStates(exerciseId: UUID): List<WorkoutState.Set> {
        return allWorkoutStates.filterIsInstance<WorkoutState.Set>()
            .filter { it.exerciseId == exerciseId }
    }

    /**
     * Returns the ordered list of workout states associated with the exercise (from the exercise's
     * container in the state machine: ExerciseState.childStates or filtered SupersetState.childStates).
     * Includes Set, CalibrationLoadSelection, and CalibrationRIRSelection in schedule order.
     */
    fun getStatesForExercise(exerciseId: UUID): List<WorkoutState> {
        val machine = stateMachine ?: return emptyList()
        return WorkoutStateQueries.statesForExercise(machine, exerciseId)
    }

    /**
     * Returns the ordered list of workout states for a superset in execution order (unified:
     * A1, B1, REST, A2, B2, ...).
     */
    fun getStatesForSuperset(supersetId: UUID): List<WorkoutState> {
        val machine = stateMachine ?: return emptyList()
        return machine.getStatesForSuperset(supersetId)
    }

    fun getWorkoutSequenceItems(): List<WorkoutStateSequenceItem> {
        return stateMachine?.sequenceSnapshot() ?: emptyList()
    }

    /**
     * Returns the total number of logical sets for an exercise, from the state machine.
     * Counts Set states only (including calibration execution sets; unilateral counts once).
     */
    fun getTotalSetCountForExercise(exerciseId: UUID): Int {
        val exerciseStates = getStatesForExercise(exerciseId)
        return WorkoutStateQueries.orderedUniqueLogicalSetIds(exerciseStates).size
    }

    private fun WorkoutState.Set.isPairedTimer() = isUnilateral &&
        (currentSetData is TimedDurationSetData || currentSetData is EnduranceSetData)

    /**
     * Returns (currentSetIndex1Based, totalSetCount) for the given exercise and current state.
     * Counters are category-aware for display: warmups count from W1, calibration sets count separately,
     * and work sets always start at 1 even when warmups or calibration sets precede them.
     */
    fun getSetCounterForExercise(exerciseId: UUID, currentState: WorkoutState): Pair<Int, Int>? {
        val currentExerciseId = WorkoutStateQueries.stateExerciseId(currentState)
        if (currentExerciseId != exerciseId) return null
        val currentSetState = currentState as? WorkoutState.Set ?: return null
        val currentKind = displayCounterKindForSetState(currentSetState) ?: return null
        // Timer sides have independent history IDs but share a programmed round.
        if (currentSetState.isPairedTimer()) {
            val rounds = getStatesForExercise(exerciseId).filterIsInstance<WorkoutState.Set>()
                .filter { it.isPairedTimer() && displayCounterKindForSetState(it) == currentKind }
                .map { it.setIndex }.distinct()
            val index = rounds.indexOf(currentSetState.setIndex)
            return if (index >= 0) index + 1 to rounds.size else null
        }
        val orderedSetIds = mutableListOf<UUID>()
        getStatesForExercise(exerciseId)
            .filterIsInstance<WorkoutState.Set>()
            .filter { setState ->
                displayCounterKindForSetState(setState) == currentKind
            }
            .forEach { setState ->
                if (setState.set.id !in orderedSetIds) {
                    orderedSetIds += setState.set.id
                }
            }
        val total = orderedSetIds.size
        if (total == 0) return null
        val currentIndex = orderedSetIds.indexOf(currentSetState.set.id)
        return if (currentIndex >= 0) Pair(currentIndex + 1, total) else null
    }

    /**
     * True when the exercise's flow actually contains warm-up sets. Exercises without
     * warm-up generation (and calibration flows that skip them) have none, so the
     * warm-up/work labeling distinction does not apply.
     */
    fun hasWarmupSetsForExercise(exerciseId: UUID): Boolean {
        return getStatesForExercise(exerciseId)
            .filterIsInstance<WorkoutState.Set>()
            .any { it.isWarmupSet }
    }

    /**
     * Resolves unilateral side index (1..intraSetTotal) from the current workout position,
     * without relying on mutable in-place counter updates on WorkoutState.Set.
     */
    fun getUnilateralSideIndex(setState: WorkoutState.Set): UInt? {
        val total = setState.intraSetTotal ?: return null
        if (!setState.isUnilateral) return null

        val machine = stateMachine ?: return setState.intraSetCounter.takeIf { it > 0u }
        if (setState.isPairedTimer()) return setState.intraSetCounter
        val targetSetId = setState.set.id
        val currentIndex = machine.currentIndex
        val currentState = machine.currentState

        val completedOccurrences = machine.allStates
            .subList(0, currentIndex + 1)
            .count { state ->
                state is WorkoutState.Set && WorkoutStateQueries.stateSetId(state) == targetSetId
            }

        val isUpcomingAfterIntraSetRest = currentState is WorkoutState.Rest &&
            currentState.isIntraSetRest &&
            (currentState.nextState as? WorkoutState.Set)?.set?.id == targetSetId

        val resolved = if (isUpcomingAfterIntraSetRest) {
            completedOccurrences + 1
        } else {
            completedOccurrences.coerceAtLeast(1)
        }

        return resolved.coerceIn(1, total.toInt()).toUInt()
    }

    suspend fun createStatesFromExercise(exercise: Exercise): List<WorkoutState> {
        return addStatesFromExercise(exercise, priorExercises = emptyList()).flatMap { item ->
            when (item) {
                is ExerciseChildItem.Normal -> listOf(item.state)
                is ExerciseChildItem.CalibrationExecutionBlock -> item.childStates
                is ExerciseChildItem.LoadSelectionBlock -> item.childStates
                is ExerciseChildItem.UnilateralSetBlock -> item.childStates
            }
        }
    }

    fun getAllExerciseCompletedSetsBefore(target: WorkoutState.Set): List<WorkoutState.Set> {
        // Find all indices where sets with matching set.id appear
        val targetSetId = target.set.id
        val matchingIndices = allWorkoutStates.mapIndexedNotNull { index, state ->
            if (state is WorkoutState.Set && WorkoutStateQueries.stateSetId(state) == targetSetId) {
                index
            } else null
        }
        
        if (matchingIndices.isEmpty()) return emptyList()
        
        // Determine which occurrence corresponds to the current position in workout flow
        val currentWorkoutState = _workoutState.value
        
        // Count how many matching sets have been completed (are in history)
        // This tells us which occurrence we're currently on (0-indexed)
        val completedMatchingSetsCount = workoutStateHistory.count { 
            it is WorkoutState.Set && it.set.id == targetSetId
        }
        
        val cutoff: Int = if (target === currentWorkoutState) {
            // If target is the current state, use the occurrence index based on completed count
            // For unilateral sets: if 0 completed, we're on first occurrence; if 1 completed, we're on second
            val occurrenceIndex = completedMatchingSetsCount.coerceAtMost(matchingIndices.size - 1)
            matchingIndices[occurrenceIndex]
        } else {
            // If target is not the current state, determine its position
            val targetIndexInHistory = workoutStateHistory.indexOfFirst { state ->
                WorkoutStateQueries.stateSetId(state) == targetSetId || state === target
            }
            if (targetIndexInHistory >= 0) {
                // Target is in history, so it's been completed
                // Count how many matching sets appear before target in history
                val matchingSetsBeforeTargetInHistory = workoutStateHistory
                    .subList(0, targetIndexInHistory)
                    .count { WorkoutStateQueries.stateSetId(it) == targetSetId }
                // Use the occurrence index that corresponds to this position
                val occurrenceIndex = matchingSetsBeforeTargetInHistory.coerceAtMost(matchingIndices.size - 1)
                matchingIndices[occurrenceIndex]
            } else {
                // Target is not in history and not current, so it's upcoming
                // Use the first occurrence that hasn't been reached yet
                matchingIndices.first()
            }
        }
        
        if (cutoff <= 0) return emptyList()

        // Get all sets before the cutoff and deduplicate by set.id
        return allWorkoutStates
            .subList(0, cutoff)
            .filterIsInstance<WorkoutState.Set>()
            .distinctBy { it.set.id }
        //.filter { it.set !is RestSet } // uncomment to exclude rest sets
    }


    /** Correct a set of the just-completed session on the device that owns its history. */
    suspend fun correctFinishedSet(context: Context, row: SetHistory, data: SetData): List<SetHistory> =
        withContext(NonCancellable + dispatchers.main) {
            require(CompletedSetCorrection.canEdit(row))
            persistCompletedSetCorrection(AppDatabase.getDatabase(context.applicationContext), row, data) { _, _ -> }
        }

    fun recordedSetForEdit(state: WorkoutState.Set): SetHistory? {
        val active = workoutState.value
        if (active is WorkoutState.Completed || active is WorkoutState.Preparing) return null
        if (active is WorkoutState.Set && active.currentSetDataState === state.currentSetDataState) return null
        return executedSetsHistory.singleOrNull { row ->
            !row.skipped && WorkoutStateQueries.matchesSetHistory(
                row, state.set.id, state.setIndex, state.exerciseId, state.supersetRound
            )
        }
    }

    /** Correct the recorded interval without replaying it or advancing the workout cursor. */
    suspend fun correctActiveWorkoutSet(expected: SetHistory, data: SetData, context: Context) {
        require(
            data is WeightSetData || data is BodyWeightSetData ||
                (data is EnduranceSetData && data.hasBeenExecuted && data.endTimer > 0) ||
                (data is TimedDurationSetData && data.hasBeenExecuted && data.endTimer in 0 until data.startTimer)
        )
        require(data::class == expected.setData::class && data != expected.setData)
        withContext(dispatchers.main) {
            sessionLifecycleMutex.withLock {
                workoutPersistenceMutex.withLock {
                    storeSetDataJob.get()?.join()
                    check(currentWorkoutHistory?.isDone != true)
                    val state = allWorkoutStates.filterIsInstance<WorkoutState.Set>().single {
                        it.exerciseId == expected.exerciseId && it.set.id == expected.setId &&
                            recordedSetForEdit(it) == expected
                    }
                    executedSetStore.upsert(expected.copy(setData = data)) { it.id == expected.id }
                    state.currentSetData = copySetData(data)
                }
                pushAndStoreWorkoutData(isDone = false, context = context)
            }
        }
    }

    fun getAllExecutedSetsByExerciseId(exerciseId: UUID): List<SetHistory> {
        // Use store's convenience method which returns an immutable snapshot
        return executedSetStore.getAllByExerciseId(exerciseId)
    }

    fun getAllSetHistoriesByExerciseId(exerciseId: UUID): List<SetHistory> {
        return latestSetHistoriesByExerciseId[exerciseId] ?: emptyList()
    }

    fun getProgressionComparisonBaselineSets(exerciseId: UUID): List<SimpleSet>? {
        val baselineExercise =
            (lastSessionWorkout?.workoutComponents?.filterIsInstance<Exercise>().orEmpty() +
                lastSessionWorkout?.workoutComponents
                    ?.filterIsInstance<Superset>()
                    .orEmpty()
                    .flatMap { it.exercises })
                .firstOrNull { it.id == exerciseId }
                ?: return null

        return baselineExercise.sets.mapNotNull { set ->
            when (set) {
                is WeightSet -> {
                    if (set.subCategory != SetSubCategory.WorkSet) return@mapNotNull null
                    SimpleSet(set.weight, set.reps)
                }
                is BodyWeightSet -> {
                    if (set.subCategory != SetSubCategory.WorkSet) return@mapNotNull null
                    val relativeBodyWeight = bodyWeight.value * ((baselineExercise.bodyWeightPercentage ?: 0.0) / 100)
                    SimpleSet(set.getWeight(relativeBodyWeight), set.reps)
                }
                else -> null
            }
        }
    }

    private fun getProgressionComparisonBaselineSet(
        exerciseId: UUID,
        setId: UUID
    ): Set? {
        return (lastSessionWorkout?.workoutComponents?.filterIsInstance<Exercise>().orEmpty() +
            lastSessionWorkout?.workoutComponents
                ?.filterIsInstance<Superset>()
                .orEmpty()
                .flatMap { it.exercises })
            .firstOrNull { it.id == exerciseId }
            ?.sets
            ?.firstOrNull { it.id == setId }
    }

    private fun buildProgressionComparisonBaselineSetData(
        exercise: Exercise,
        set: Set
    ): SetData {
        var baselineSetData = initializeSetData(set)
        baselineSetData = when (baselineSetData) {
            is BodyWeightSetData -> {
                val percentage = exercise.bodyWeightPercentage ?: 0.0
                baselineSetData.copy(
                    relativeBodyWeightInKg = bodyWeight.value * (percentage / 100),
                    bodyWeightPercentageSnapshot = percentage,
                    volume = baselineSetData.calculateVolume()
                )
            }
            is WeightSetData -> baselineSetData.copy(volume = baselineSetData.calculateVolume())
            else -> baselineSetData
        }
        return baselineSetData
    }

    /**
     * Gets the actual executed sets from the last completed workout for a given exercise.
     * Returns null if no completed workout exists.
     */
    suspend fun getLastCompletedWorkoutExecutedSets(exerciseId: UUID): List<SimpleSet>? {
        return withContext(dispatchers.io) {
            return@withContext workoutSessionLifecycleService.getLastCompletedWorkoutExecutedSets(
                workoutGlobalId = selectedWorkout.value.globalId,
                currentWorkoutHistoryId = currentWorkoutHistory?.id,
                exerciseId = exerciseId
            )
        }
    }

    private suspend fun preProcessExercises() {
        val exercises =
            selectedWorkout.value.workoutComponents.filterIsInstance<Exercise>() + selectedWorkout.value.workoutComponents.filterIsInstance<Superset>().flatMap { it.exercises }
        val validExercises = exercises.filter { exercise ->
            exercise.progressionMode != ProgressionMode.OFF &&
                !exercise.requiresLoadCalibration &&
                exercise.loadHistoryPolicy != LoadHistoryPolicy.PRESCRIBED_WEIGHT
        }
        val latestSetHistoryByKey = latestSetHistoryMap.entries.associate { (key, value) ->
            (key.exerciseId to key.setId) to value
        }
        validExercises.forEach { exercise ->
            // Weekly templates already contain the reviewed reps, rests and set count.
            if (selectedWorkout.value.nativeWeeklyProgression && exercise.recurringExerciseId != null) {
                return@forEach
            }
            val sessionDecision = computeSessionDecision(exercise)
            val applicableHistory = if (exercise.recurringExerciseId != null) {
                emptyMap<Pair<UUID, UUID>, SetHistory>()
            } else latestSetHistoryByKey
            val validSets = workoutProgressionService.buildPreProcessedSets(
                exercise = exercise,
                latestSetHistoryByKey = applicableHistory,
                sessionDecision = sessionDecision
            )
            updateWorkout(
                exercise,
                exercise.copy(
                    sets = validSets,
                    requiredAccessoryEquipmentIds = exercise.requiredAccessoryEquipmentIds ?: emptyList()
                )
            )
        }
        lastSessionWorkout = _selectedWorkout.value.copy()
    }

    private fun applyProgressions() {
        val exercises =
            selectedWorkout.value.workoutComponents.filterIsInstance<Exercise>() + selectedWorkout.value.workoutComponents.filterIsInstance<Superset>().flatMap { it.exercises }
        val validExercises = exercises.filter { exercise ->
            exercise.enabled &&
                exercise.progressionMode != ProgressionMode.OFF &&
                !exercise.requiresLoadCalibration &&
                exercise.loadHistoryPolicy != LoadHistoryPolicy.PRESCRIBED_WEIGHT &&
                exerciseProgressionByExerciseId.containsKey(exercise.id)
        }
        validExercises.forEach { exercise ->
            val exerciseProgression = exerciseProgressionByExerciseId[exercise.id]!!.first
            val newExercise = workoutProgressionService.buildExerciseWithProgression(
                exercise = exercise,
                plan = exerciseProgression,
                nativeWeeklyProgression = selectedWorkout.value.nativeWeeklyProgression,
                bodyWeightKg = bodyWeight.value
            )
            updateWorkout(exercise, newExercise)
        }
        initializeExercisesMaps(selectedWorkout.value)
    }

    protected suspend fun generateProgressions() {
        val generationResult = workoutProgressionService.generateProgressions(
            selectedWorkout = selectedWorkout.value,
            bodyWeightKg = bodyWeight.value,
            getEquipmentById = ::getEquipmentById,
            getWeightByEquipment = ::getWeightByEquipment,
            weightsByEquipment = weightsByEquipment,
            latestSetHistoriesByExerciseId = latestSetHistoriesByExerciseId
        )
        exerciseProgressionByExerciseId.clear()
        exerciseProgressionByExerciseId.putAll(generationResult.progressionByExerciseId)
        plateauReasonByExerciseId.clear()
        plateauReasonByExerciseId.putAll(generationResult.plateauReasonByExerciseId)
    }

    suspend fun computeSessionDecision(
        exercise: Exercise,
    ): SessionDecision {
        return workoutProgressionService.computeSessionDecision(exercise)
    }

    /**
     * Advances the state machine to the set/rest matching the current workout record and restores
     * timer state for time-based sets. Part of the shared resume-from-record flow; call after
     * [resumeWorkoutFromRecord] when the session is ready (e.g. after Preparing screen).
     */
    fun resumeLastState() {
        if (isSessionHydrationInFlight()) {
            return
        }

        val executedSetHistories = executedSetStore.executedSets.value

        if (_workoutRecord == null) {
            if (stateMachine != null) {
                updateStateFlowsFromMachine()
            }
            reEvaluateDimmingForCurrentState()
            return
        }

        fun isTargetResumeState(state: WorkoutState?): Boolean {
            if (state !is WorkoutState.Set) return false
            return WorkoutStateQueries.matchesExerciseAndOrder(
                state = state,
                exerciseId = _workoutRecord!!.exerciseId,
                order = _workoutRecord!!.setIndex
            )
        }

        // When we land on Preparing before resuming, the state machine already knows the real state.
        // Sync the UI-facing state so comparisons run against the latest value.
        val currentState = _workoutState.value
        if (isTargetResumeState(currentState) && currentState is WorkoutState.Set) {
            workoutTimerRestoreService.restoreTimerForTimeSet(currentState, executedSetHistories, TAG)
            if (_sessionPhase.value == WorkoutSessionPhase.RESUMING ||
                _sessionPhase.value == WorkoutSessionPhase.READY
            ) {
                updateStateFlowsFromMachine()
            }
            reEvaluateDimmingForCurrentState()
            return
        }

        // When we landed on Rest (after the Set matching workoutRecord), stay on Rest; do not advance.
        val machine = stateMachine
        if (currentState is WorkoutState.Rest && machine != null) {
            val idx = machine.currentIndex
            if (idx > 0) {
                val previousState = machine.allStates[idx - 1]
                if (previousState is WorkoutState.Set &&
                    WorkoutStateQueries.matchesExerciseAndOrder(
                        state = previousState,
                        exerciseId = _workoutRecord!!.exerciseId,
                        order = _workoutRecord!!.setIndex
                    )
                ) {
                    Log.d(TAG, "Resume on Rest after set matching record: staying on Rest")
                    if (_sessionPhase.value == WorkoutSessionPhase.RESUMING ||
                        _sessionPhase.value == WorkoutSessionPhase.READY
                    ) {
                        updateStateFlowsFromMachine()
                    }
                    reEvaluateDimmingForCurrentState()
                    return
                }
            }
        }

        enterResumingPhase()
        launchMain {
            try {
                if (_workoutState.value is WorkoutState.Preparing && stateMachine != null) {
                    updateStateFlowsFromMachine()
                }

                while (true) {
                    if (_workoutState.value is WorkoutState.Completed) break
                    val machineState = stateMachine?.currentState ?: break

                    if (isTargetResumeState(machineState) && machineState is WorkoutState.Set) {
                        workoutTimerRestoreService.restoreTimerForTimeSet(machineState, executedSetHistories, TAG)
                        // Go to the next non-rest state after the target set.
                        do {
                            goToNextState()
                        } while (_workoutState.value is WorkoutState.Rest)
                        break
                    }

                    goToNextState()
                }
            } finally {
                if (stateMachine != null) {
                    updateStateFlowsFromMachine()
                } else if (
                    _sessionPhase.value == WorkoutSessionPhase.RESUMING &&
                    !isSessionHydrationInFlight()
                ) {
                    markPreparingDataLoaded()
                    rebuildScreenState()
                } else {
                    rebuildScreenState()
                }
            }
        }
    }

    /**
     * Attempts to move the current state machine pointer to a recovery target.
     * Returns true when a matching state was found and selected.
     */
    fun moveToRecoveredState(
        stateType: String,
        exerciseId: UUID?,
        setId: UUID?,
        setIndex: UInt?,
        restOrder: UInt?,
        activateSession: Boolean = true
    ): Boolean {
        val machine = stateMachine ?: return false
        if (machine.allStates.isEmpty()) return false

        val targetIndex = RecoveryStateIndexFinder.findRecoveryStateIndex(
            allStates = machine.allStates,
            stateType = stateType,
            exerciseId = exerciseId,
            setId = setId,
            setIndex = setIndex,
            restOrder = restOrder
        ) ?: return false

        stateMachine = machine.withCurrentIndex(targetIndex)
        updateStateFlowsFromMachine(activateSession = activateSession)

        val setState = _workoutState.value as? WorkoutState.Set
        if (setState != null) {
            val executedSetHistories = executedSetStore.executedSets.value
            workoutTimerRestoreService.restoreTimerForTimeSet(setState, executedSetHistories, TAG)
        }

        return true
    }

    protected fun exportRecoveryStateMachine(): Pair<List<WorkoutStateSequenceItem>, Int>? {
        val machine = stateMachine ?: return null
        return machine.sequenceSnapshot() to machine.currentIndex
    }

    protected fun cadenceRotationOrdersSnapshot(): Map<UUID, List<Int>> = supersetRotationOrders.toMap()

    protected fun restoreRecoveryStateMachine(
        sequence: List<WorkoutStateSequenceItem>,
        currentIndex: Int,
        activateSession: Boolean = true,
        rotationOrders: Map<UUID, List<Int>> = emptyMap()
    ): Boolean {
        if (sequence.isEmpty()) return false
        val machine = runCatching {
            WorkoutStateMachine.fromSequence(sequence, { LocalDateTime.now() }, currentIndex)
        }.getOrNull() ?: return false

        supersetRotationOrders.clear()
        supersetRotationOrders.putAll(rotationOrders)
        cadenceSlotCursor = -1
        populateNextStateForRest(machine)
        stateMachine = machine
        populateNextStateSets()
        updateStateFlowsFromMachine(activateSession = activateSession)
        return true
    }

    /**
     * Clears the previous session's completion push identity before a new session owns the
     * tracker. A stale Running/Succeeded attempt from a finished workout must not suppress or
     * bind the next workout's final save; start and successful resume both call this.
     */
    private suspend fun resetCompletionTrackingForNewSession() {
        sessionLifecycleMutex.withLock {
            completionPushTracker.reset()
            _completionPushCompleted.value = false
            pendingCompletionEndReason = WorkoutSessionEndReason.COMPLETED
            completionEndTime = null
        }
    }

    private suspend fun resetWorkoutRuntimeState() {
        resetCompletionTrackingForNewSession()
        stateMachine = null
        supersetRotationOrders.clear()
        cadenceSlotCursor = -1
        setStates.clear()
        weightsByEquipment.clear()
        executedSetStore.clear()
        executedRestStore.clear()
        heartStreams.values.forEach { it.clear() }
        ibiStreams.values.forEach { it.clear() }
        heartStreamTimes.values.forEach { it.clear() }
        heartStreams.clear()
        ibiStreams.clear()
        heartStreamTimes.clear()
        cyclingPowerSamples.clear()
        cyclingPowerDisplayAccumulator.reset()
        _cyclingPowerDisplay.value = com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerDisplayValues()
        resetCyclingPowerSegment()
        timedCueTracker.reset()
        _timedCueEvent.value = null
        hrTimelineAnchorNanos = null
        hrTimelineStartEpochMs = null
        latestHeartRateSampleMillis = null
        _latestHeartRateBpm.intValue = 0
        liveCalorieFreshness.reset()
        liveCalorieAccumulator.reset()
        structuredSessionCalories.reset()
        _structuredSessionCaloriesKcal.intValue = 0
        pendingHrSourceRestore = null
        _availableHeartRateSources.value = listOf(HeartRateSource.WATCH_SENSOR)
        resetDerivedSignals()
        startWorkoutTime = null
        currentWorkoutHistory = null
        setWorkoutPaused(false)
    }

    private fun resetDerivedSignals() {
        restIbiBuffer.clear()
        lastRestIbiSample = null
        motionStill = true
        completedRestRmssdMs.clear()
        completedRestSdnnMs.clear()
        _restHrvRmssdMs.value = null
        _restHrvSdnnMs.value = null
    }

    private suspend fun prepareWorkoutForStart(foundWorkout: Workout) {
        val readiness = WorkoutStartReadinessEvaluator.evaluate(foundWorkout)
        if (!readiness.isReady) {
            Log.e(TAG, "Refusing to start workout '${foundWorkout.name}': ${readiness.blocker}")
            _workoutStartBlocker.value = readiness.blocker
            markSessionReady()
            return
        }
        _selectedWorkout.value = foundWorkout
        supersetRotationOrders.clear()
        cadenceSlotCursor = -1
        rebuildScreenState()
        hydrateSelectedWorkoutTemplateForSession()

        val workoutSequence = generateWorkoutStates()
        if (workoutSequence.isEmpty()) {
            Log.e(TAG, "Refusing to start workout '${foundWorkout.name}': no executable states")
            _workoutStartBlocker.value = WorkoutStartReadinessEvaluator.evaluate(foundWorkout).blocker
                ?: WorkoutStartBlocker.NoExecutableExercises
            markSessionReady()
            return
        }
        val machine = initializeStateMachine(workoutSequence, 0)
        populateNextStateForRest(machine)
        stateMachine = machine
        populateNextStateSets()
        markSessionReady()
        triggerWorkoutNotification()
    }

    /**
     * Validates whether the selected workout can produce an executable session.
     * Empty exercises are valid drafts but make the workout unstartable.
     */
    fun workoutStartReadiness(): WorkoutStartReadiness {
        val workout = resolveWorkoutTemplateForSession(_selectedWorkoutId.value)
            ?: selectedWorkout.value.takeIf { it.id == _selectedWorkoutId.value }
            ?: return WorkoutStartReadiness(WorkoutStartBlocker.WorkoutUnavailable)
        return WorkoutStartReadinessEvaluator.evaluate(workout)
    }

    fun consumeWorkoutStartBlocker() {
        _workoutStartBlocker.value = null
    }

    /**
     * Returns false when the execution boundary rejects the workout (e.g. an exercise has no
     * sets). Callers must not navigate into a session that was not started.
     */
    open fun startWorkout(): Boolean {
        val readiness = workoutStartReadiness()
        if (!readiness.isReady) {
            _workoutStartBlocker.value = readiness.blocker
            Log.w(TAG, "Workout start blocked: ${readiness.blocker}")
            return false
        }
        _workoutStartBlocker.value = null

        val selectedWorkoutIdSnapshot = _selectedWorkoutId.value
        val workoutsSnapshot = _workouts.value
        launchSessionHydration(SessionHydrationTrigger.START) {
            // Publish Preparing before moving hydration to the IO dispatcher. Otherwise the
            // workout destination can initially compose the previous session state and never
            // visibly enter its minimum-duration preparation UI.
            enterPreparingPhase()
            rebuildScreenState()

            withContext(dispatchers.io) {
                try {
                    clearCompletionPushCompleted()
                    _enableWorkoutNotificationFlow.value = null
                    _currentScreenDimmingState.value = false

                    resetWorkoutRuntimeState()

                    val foundWorkout = workoutSessionOrchestrator.selectWorkout(
                        workouts = workoutsSnapshot,
                        selectedWorkoutId = selectedWorkoutIdSnapshot
                    )
                    
                    if (foundWorkout == null) {
                        Log.e(TAG, "Workout not found for id: $selectedWorkoutIdSnapshot")
                        markSessionReady()
                        return@withContext
                    }

                    prepareWorkoutForStart(foundWorkout)
                } catch (e: Exception) {
                    Log.e(TAG, "Error in startWorkout()", e)
                    val currentState = _workoutState.value
                    if (currentState is WorkoutState.Preparing) {
                        markSessionReady()
                    }
                    throw e
                }
            }
        }
        return true
    }

    protected suspend fun restoreExecutedSets() {
        workoutSessionLifecycleService.restoreExecutedSetsForWorkoutHistory(
            workout = selectedWorkout.value,
            workoutHistoryId = currentWorkoutHistory?.id ?: _workoutRecord?.workoutHistoryId
        )
    }

    protected suspend fun loadWorkoutHistory() {
        val workout = selectedWorkout.value
        val familyWorkouts = workout.recurringSessionId?.let { recurringSessionId ->
            (workoutStore.workouts.filter { it.isActive && it.recurringSessionId == recurringSessionId } + workout)
                .distinctBy { it.id }
        } ?: listOf(workout)
        val loadedHistory = workoutSessionLifecycleService.loadWorkoutHistory(
            workout = workout,
            familyWorkouts = familyWorkouts,
            allWorkoutVersions = workoutStore.workouts,
        )
        latestSetHistoriesByExerciseId.clear()
        latestSetHistoriesByExerciseId.putAll(loadedHistory.latestSetHistoriesByExerciseId)
        latestSetHistoryMap.clear()
        loadedHistory.latestSetHistoryByExerciseAndSetId.forEach { (key, value) ->
            latestSetHistoryMap[SetKey(key.first, key.second)] = value
        }
    }

    /** One completed-session snapshot from the database bound to this view model's active profile. */
    suspend fun getCompletedWorkoutHistoriesForCurrentProfile(): List<WorkoutHistory> =
        withContext(dispatchers.io) {
            workoutHistoryDao.getAllWorkoutHistoriesByIsDone().filter { it.isNormallyCompleted() }
        }

    /** The exact session just persisted by the completion flow, including early finishes. */
    fun completedWorkoutHistoryForRecap(): WorkoutHistory? = currentWorkoutHistory?.takeIf { it.isDone }

    private suspend fun hydrateSelectedWorkoutTemplateForSession() {
        val template = selectedWorkout.value
        loadWorkoutHistory()
        materializeRecurringLoadsForSession()
        preProcessExercises()
        generateProgressions()
        applyProgressions()
        for (exercise in template.workoutComponents.filterIsInstance<Exercise>().filter { it.enabled }) {
            val decision = calculateDurationProgression(
                template, exercise, workoutStore, workoutHistoryDao, setHistoryDao
            ) ?: continue
            val preparedExercise = selectedWorkout.value.workoutComponents.filterIsInstance<Exercise>()
                .firstOrNull { it.id == exercise.id } ?: continue
            updateWorkout(preparedExercise, preparedExercise.copy(sets = preparedExercise.sets.map { set ->
                if (set is com.gabstra.myworkoutassistant.shared.sets.TimedDurationSet) {
                    set.copy(timeInMillis = decision.nextSeconds * 1000, shouldReapplyHistoryToSet = false,
                        durationProgressionSnapshot = decision.prescription)
                } else set
            }))
            Log.d(TAG, decision.asFactBlock())
        }
        initializeExercisesMaps(selectedWorkout.value)
    }

    private fun materializeRecurringLoadsForSession() {
        val workout = selectedWorkout.value
        fun prepareExercise(exercise: Exercise): Exercise =
            if (exercise.recurringExerciseId != null &&
                exercise.loadHistoryPolicy == LoadHistoryPolicy.LAST_WORKING_LOAD
            ) {
                exercise.withHistoryPolicyLoads(
                    latestSetHistoryMap.entries
                        .filter { it.key.exerciseId == exercise.id }
                        .associate { (key, value) -> key.setId to value },
                    nativeWeeklyProgression = workout.nativeWeeklyProgression
                )
            } else exercise

        _selectedWorkout.value = workout.copy(workoutComponents = workout.workoutComponents.map { component ->
            when (component) {
                is Exercise -> prepareExercise(component)
                is Superset -> component.copy(exercises = component.exercises.map(::prepareExercise))
                else -> component
            }
        })
    }

    private var structuredCaloriesPrefs: android.content.SharedPreferences? = null

    /** Keeps the session estimate across process death; the watch overrides with its own store. */
    fun initStructuredSessionCalorieStore(context: Context) {
        structuredCaloriesPrefs = context.applicationContext
            .getSharedPreferences("structured_session_calories", Context.MODE_PRIVATE)
    }

    protected open fun persistStructuredSessionCalories(historyId: UUID, totalKcal: Double) {
        structuredCaloriesPrefs?.edit()?.putString("historyId", historyId.toString())
            ?.putLong("totalBits", totalKcal.toRawBits())?.apply()
    }

    protected open fun loadStructuredSessionCalories(historyId: UUID): Double? {
        val prefs = structuredCaloriesPrefs ?: return null
        if (prefs.getString("historyId", null) != historyId.toString() || !prefs.contains("totalBits")) return null
        return Double.fromBits(prefs.getLong("totalBits", 0L)).takeIf { it.isFinite() && it >= 0.0 }
    }

    private fun restoreStructuredSessionCalories(historyId: UUID) {
        val restored = loadStructuredSessionCalories(historyId)
        structuredSessionCalories.restore(restored ?: 0.0, restored != null)
        _structuredSessionCaloriesKcal.intValue = structuredSessionCalories.totalKcal.roundToInt()
    }

    fun structuredSessionCaloriesOrNull(): Int? =
        _structuredSessionCaloriesKcal.intValue.takeIf { structuredSessionCalories.hasEstimate }

    fun setActiveHrSource(source: HeartRateSource) {
        // Explicit selection supersedes automatic fallback, even if it confirms the watch.
        pendingHrSourceRestore = null
        applyActiveHrSource(source)
    }

    private fun applyActiveHrSource(source: HeartRateSource) {
        if (_activeHeartRateSource.value != source) {
            latestHeartRateSampleMillis = null
            liveCalorieFreshness.reset()
            liveCalorieAccumulator.breakRun()
            structuredSessionCalories.breakRun()
            _latestHeartRateBpm.intValue = 0
        }
        _activeHeartRateSource.value = source
    }

    suspend fun effectiveCyclingFtpWatts(): Int? {
        val store = workoutStore
        store.cyclingFtpWatts?.takeIf { it > 0 }?.let { return it }
        val testIds = store.workouts.filter { workout ->
            workout.workoutComponents.any { it is Exercise && it.ftpTest20Min }
        }.map { it.id }
        if (testIds.isEmpty() || !::workoutHistoryDao.isInitialized) return null
        return store.effectiveCyclingFtpWatts(workoutHistoryDao.getWorkoutHistoriesByWorkoutIds(testIds))
    }

    private val cyclingPowerSamples = ConcurrentLinkedQueue<com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerHistorySample>()
    private val cyclingPowerDisplayAccumulator = com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerDisplayAccumulator()
    private val _cyclingPowerDisplay = MutableStateFlow(com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerDisplayValues())
    val cyclingPowerDisplay = _cyclingPowerDisplay.asStateFlow()
    private var cyclingPowerSegmentId: UUID? = null
    private var cyclingPowerSegmentState: WorkoutState.Set? = null
    private var cyclingPowerSegmentStart: LocalDateTime? = null

    private fun resetCyclingPowerSegment() {
        cyclingPowerSegmentId = null
        cyclingPowerSegmentState = null
        cyclingPowerSegmentStart = null
    }

    fun registerCyclingPower(reading: com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerReading) {
        if (_sessionPhase.value != WorkoutSessionPhase.ACTIVE || _isPaused.value) {
            _cyclingPowerDisplay.value = cyclingPowerDisplayAccumulator.add(com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerHistorySample(
                epochTimeMs = reading.epochTimeMs, watts = reading.measurement.watts, cadenceRpm = reading.cadenceRpm,
                leftBalancePercent = reading.measurement.leftBalancePercent, elapsedRealtimeNanos = reading.elapsedRealtimeNanos,
            ))
            return
        }
        val state = _workoutState.value as? WorkoutState.Set
        val isTimedSet = state?.currentSetData is TimedDurationSetData || state?.currentSetData is EnduranceSetData
        val timerRunning = !isTimedSet || workoutTimerService.timerUiStates.value[state.set.id]?.isRunning == true
        val started = state?.startTime?.takeIf { timerRunning }
        if (state == null || started == null) {
            resetCyclingPowerSegment()
        } else if (cyclingPowerSegmentState !== state || cyclingPowerSegmentStart != started) {
            cyclingPowerSegmentId = UUID.randomUUID()
            cyclingPowerSegmentState = state
            cyclingPowerSegmentStart = started
        }
        val sample = com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerHistorySample(
            epochTimeMs = reading.epochTimeMs,
            watts = reading.measurement.watts,
            cadenceRpm = reading.cadenceRpm,
            leftBalancePercent = reading.measurement.leftBalancePercent,
            exerciseId = state?.exerciseId?.takeIf { started != null },
            setId = state?.set?.id?.takeIf { started != null },
            segmentId = cyclingPowerSegmentId,
            elapsedRealtimeNanos = reading.elapsedRealtimeNanos,
        )
        cyclingPowerSamples.add(sample)
        _cyclingPowerDisplay.value = cyclingPowerDisplayAccumulator.add(sample)
    }

    private fun beatsFor(source: HeartRateSource): ConcurrentLinkedQueue<Int> =
        heartStreams.getOrPut(source) { ConcurrentLinkedQueue() }

    private fun ibisFor(source: HeartRateSource): ConcurrentLinkedQueue<List<Int>> =
        ibiStreams.getOrPut(source) { ConcurrentLinkedQueue() }

    private fun timesFor(source: HeartRateSource): ConcurrentLinkedQueue<Long> =
        heartStreamTimes.getOrPut(source) { ConcurrentLinkedQueue() }

    /** Milliseconds since the session timeline anchor, creating it on first use. */
    private fun hrOffsetMillis(): Long {
        val anchor = hrTimelineAnchorNanos ?: System.nanoTime().also {
            hrTimelineAnchorNanos = it
            hrTimelineStartEpochMs = System.currentTimeMillis()
        }
        return ((System.nanoTime() - anchor) / 1_000_000L).coerceAtLeast(0L)
    }

    /** Re-anchors the timeline so new samples continue right after the restored one. */
    private fun resumeHrTimeline(lastOffsetMillis: Long) {
        hrTimelineAnchorNanos = System.nanoTime() - lastOffsetMillis * 1_000_000L
    }

    /** Snapshot of every source's stream, serialised by enum name. */
    fun heartRateStreamSnapshot(): Map<String, List<Int>> =
        heartStreams.mapKeys { (source, _) -> source.name }
            .mapValues { (_, beats) -> beats.toList() }

    fun heartRateStreamTimesSnapshot(): Map<String, List<Long>> =
        heartStreamTimes.mapKeys { (source, _) -> source.name }
            .mapValues { (_, times) -> times.toList() }

    fun heartRateStreamsStartEpochMs(): Long? = hrTimelineStartEpochMs

    fun setHrSourceAvailable(source: HeartRateSource, available: Boolean) {
        val current = _availableHeartRateSources.value
        if (available) {
            if (source in current) return
            // Watch first, then the configured straps in connection order.
            _availableHeartRateSources.value = (current + source)
                .sortedBy { if (it == HeartRateSource.WATCH_SENSOR) 0 else 1 }
        } else {
            if (source !in current || _availableHeartRateSources.value.size == 1) return
            _availableHeartRateSources.value = current - source
            if (_activeHeartRateSource.value == source) {
                if (pendingHrSourceRestore == null) pendingHrSourceRestore = source
                applyActiveHrSource(
                    _availableHeartRateSources.value.firstOrNull() ?: HeartRateSource.WATCH_SENSOR
                )
            }
        }
    }

    open fun registerHeartBeat(
        heartBeat: Int,
        ibiList: List<Int> = emptyList(),
        source: HeartRateSource = HeartRateSource.WATCH_SENSOR,
    ) {
        // Every source is recorded side by side with its own arrival time.
        beatsFor(source).add(heartBeat)
        ibisFor(source).add(ibiList)
        timesFor(source).add(hrOffsetMillis())
        setHrSourceAvailable(source, true)
        // A BLE connection alone is not proof the subscription has resumed.
        if (source == pendingHrSourceRestore && heartBeat > 0) setActiveHrSource(source)
        if (source != _activeHeartRateSource.value) return

        val sampleMillis = System.nanoTime() / 1_000_000L
        latestHeartRateSampleMillis = sampleMillis
        _latestHeartRateBpm.intValue = heartBeat
        if (_sessionPhase.value == WorkoutSessionPhase.ACTIVE && !_isPaused.value && heartBeat > 0) {
            val profile = _screenState.value
            val weight = _bodyWeight.doubleValue
            val age = _userAge.intValue
            if (weight.isFinite() && weight > 0.0 && age in 1..120) {
                val rate = estimateKcalPerMinute(
                    heartRateBpm = heartBeat, weightKg = weight, ageYears = age,
                    female = profile.userFemale, vo2MaxMlKgMin = profile.userVo2MaxMlKgMin,
                    maxHeartRateBpm = getEffectiveMaxHeartRate(age, profile.measuredMaxHeartRate),
                    restingHeartRateBpm = profile.restingHeartRate,
                ).coerceAtLeast(0.0)
                structuredSessionCalories.sample(source.name, sampleMillis, rate)
                _structuredSessionCaloriesKcal.intValue = structuredSessionCalories.totalKcal.roundToInt()
                if (structuredSessionCalories.hasEstimate) {
                    currentWorkoutHistory?.id?.let { persistStructuredSessionCalories(it, structuredSessionCalories.totalKcal) }
                }
            } else structuredSessionCalories.breakRun()
        } else structuredSessionCalories.breakRun()

        // A moving wrist makes beat detection unreliable: only accumulate IBI while still.
        val rest = _workoutState.value as? WorkoutState.Rest ?: return
        if (!motionStill || rest.awaitingRepeatChoice) return
        if (ibiList.isNotEmpty() && ibiList != lastRestIbiSample) {
            lastRestIbiSample = ibiList
            restIbiBuffer.addAll(ibiList)
            val restBeats = restIbiBuffer.toList()
            _restHrvRmssdMs.value = HrvEstimation.rmssd(restBeats)
            _restHrvSdnnMs.value = HrvEstimation.sdnn(restBeats)
        }
    }

    /** Motion gate for HRV; fed from the capture accelerometer on the wear side. */
    fun registerMotionStillness(still: Boolean) {
        motionStill = still
    }

    /**
     * Folds one live HR sample into the per-set calorie estimate. [elapsedMillis]
     * is the active set's on-screen elapsed clock, so paused time and time after
     * the set ends are charged nothing. Timer screens feed this on every display
     * tick while calories are shown; [resetLiveCalorieAccumulator] starts a
     * fresh run when a set (re)starts.
     */
    fun feedLiveCalorieSample(heartRateBpm: Int, elapsedMillis: Long) {
        val nowMillis = System.nanoTime() / 1_000_000L
        val sampleMillis = latestHeartRateSampleMillis
        if (!liveCalorieFreshness.canContinue(sampleMillis, nowMillis)) {
            liveCalorieAccumulator.breakRun()
        }
        if (heartRateBpm <= 0 || sampleMillis == null || nowMillis - sampleMillis !in 0L..15_000L) {
            _liveCaloriesPerMinute.intValue = 0
            return
        }
        val screenProfile = _screenState.value
        val cumulativeKcal = liveCalorieAccumulator.onSample(heartRateBpm, elapsedMillis) { hr ->
            estimateKcalPerMinute(
                heartRateBpm = hr,
                weightKg = _bodyWeight.doubleValue,
                ageYears = _userAge.intValue,
                female = screenProfile.userFemale,
                vo2MaxMlKgMin = screenProfile.userVo2MaxMlKgMin,
                maxHeartRateBpm = getEffectiveMaxHeartRate(
                    screenProfile.userAge,
                    screenProfile.measuredMaxHeartRate,
                ),
                restingHeartRateBpm = screenProfile.restingHeartRate,
            )
        }
        _liveCaloriesKcal.intValue = cumulativeKcal.roundToInt()
        _liveCaloriesPerMinute.intValue = estimateKcalPerMinute(
            heartRateBpm = heartRateBpm,
            weightKg = _bodyWeight.doubleValue,
            ageYears = _userAge.intValue,
            female = screenProfile.userFemale,
            vo2MaxMlKgMin = screenProfile.userVo2MaxMlKgMin,
            maxHeartRateBpm = getEffectiveMaxHeartRate(
                screenProfile.userAge,
                screenProfile.measuredMaxHeartRate,
            ),
            restingHeartRateBpm = screenProfile.restingHeartRate,
        ).coerceAtLeast(0.0).roundToInt()
    }

    fun resetLiveCalorieAccumulator() {
        liveCalorieAccumulator.reset()
        liveCalorieFreshness.reset()
        _liveCaloriesKcal.intValue = 0
        _liveCaloriesPerMinute.intValue = 0
    }

    internal fun updateWorkout(currentExercise: Exercise, updatedExercise: Exercise) {
        val updatedComponents = updateWorkoutComponentsRecursively(
            _selectedWorkout.value.workoutComponents,
            currentExercise,
            updatedExercise
        )
        val updatedWorkout = _selectedWorkout.value.copy(workoutComponents = updatedComponents)
        _selectedWorkout.value = updatedWorkout
        initializeExercisesMaps(updatedWorkout)
        rebuildScreenState()
    }

    internal suspend fun persistSelectedWorkoutDefinition(
        editIntent: WatchWorkoutDefinitionEditIntent? = null,
    ): WatchWorkoutDefinitionEditResult? {
        // _selectedWorkout is session-hydrated (progression/history change set values), so it must
        // never replace the store definition wholesale. Persist only the fields named by the edit.
        val intent = editIntent ?: return null
        return when (val result = workoutStore.applyWatchWorkoutDefinitionEditLocally(intent)) {
            is WatchWorkoutDefinitionEditResult.Applied -> {
                updateWorkoutStore(result.workoutStore)
                workoutStoreRepository.saveWorkoutStore(result.workoutStore)
                onWorkoutDefinitionChanged(result.workoutStore, intent)
                result
            }
            is WatchWorkoutDefinitionEditResult.AlreadyApplied -> {
                Log.d(TAG, "Workout definition edit was already present in the local store")
                // The phone may still be missing an edit the watch already has (for example after
                // a failed previous transfer), so retry the same idempotent intent there.
                onWorkoutDefinitionChanged(result.workoutStore, intent)
                result
            }
            is WatchWorkoutDefinitionEditResult.Rejected -> {
                Log.e(
                    TAG,
                    "Rejected local workout definition edit: ${result.reason}",
                )
                onWorkoutDefinitionPersistRejected(result.reason)
                result
            }
        }
    }

    /**
     * Reports a definition-edit failure that was detected before it could be turned into an
     * intent (for example a missing persisted definition). Callers must not advance the session.
     */
    internal suspend fun reportWorkoutDefinitionPersistRejected(reason: String) {
        onWorkoutDefinitionPersistRejected(reason)
    }

    protected open suspend fun onWorkoutDefinitionPersistRejected(reason: String) = Unit

    protected open suspend fun onWorkoutDefinitionChanged(
        updatedWorkoutStore: WorkoutStore,
        editIntent: WatchWorkoutDefinitionEditIntent?,
    ) = Unit

    suspend fun updateExerciseEquipmentForCurrentWorkout(
        exerciseId: UUID,
        equipmentId: UUID?
    ): Boolean = viewModelScope.async(exceptionContext() + dispatchers.main) {
        // Refresh replaces the initiating screen; its disposal must not cancel the rebuild.
        updateExerciseEquipmentForCurrentWorkoutOwned(exerciseId, equipmentId)
    }.await()

    private suspend fun updateExerciseEquipmentForCurrentWorkoutOwned(
        exerciseId: UUID,
        equipmentId: UUID?
    ): Boolean {
        val currentState = _workoutState.value as? WorkoutState.Set ?: return false
        if (_isRefreshing.value || currentState.exerciseId != exerciseId || currentState.isCalibrationSet) {
            return false
        }
        if (currentState.set !is WeightSet && currentState.set !is BodyWeightSet) return false

        val currentExercise = exercisesById[exerciseId] ?: return false
        if (currentExercise.exerciseType != ExerciseType.WEIGHT &&
            currentExercise.exerciseType != ExerciseType.BODY_WEIGHT
        ) {
            return false
        }
        if (currentExercise.exerciseType == ExerciseType.WEIGHT && equipmentId == null) return false
        val requestedEquipment = equipmentId?.let(::getEquipmentById)
        if (equipmentId != null && requestedEquipment == null) return false
        if (requestedEquipment != null && !requestedEquipment.isCompatibleWith(currentExercise.exerciseType)) {
            return false
        }
        if (currentExercise.equipmentId == equipmentId) return true

        val oldMachine = stateMachine ?: return false
        val refreshRequest = workoutRefreshService.createRefreshRequest(
            isRefreshing = false,
            currentState = currentState,
            oldHistory = oldMachine.history
        ) ?: return false

        val selectedEquipment = requestedEquipment
        val selectedEquipmentWeights = getWeightByEquipment(selectedEquipment)
        val preservedSetData = copySetData(currentState.currentSetData).let { setData ->
            when {
                setData is BodyWeightSetData && equipmentId == null -> {
                    setData.copy(
                        additionalWeight = 0.0,
                        volume = setData.copy(additionalWeight = 0.0).calculateVolume()
                    )
                }
                setData is BodyWeightSetData && selectedEquipmentWeights.isNotEmpty() -> {
                    val closestWeight = selectedEquipmentWeights.minByOrNull {
                        kotlin.math.abs(it - setData.additionalWeight)
                    } ?: setData.additionalWeight
                    setData.copy(
                        additionalWeight = closestWeight,
                        volume = setData.copy(additionalWeight = closestWeight).calculateVolume()
                    )
                }
                setData is WeightSetData && selectedEquipmentWeights.isNotEmpty() -> {
                    val closestWeight = selectedEquipmentWeights.minByOrNull {
                        kotlin.math.abs(it - setData.actualWeight)
                    } ?: setData.actualWeight
                    setData.copy(
                        actualWeight = closestWeight,
                        volume = setData.copy(actualWeight = closestWeight).calculateVolume()
                    )
                }
                else -> setData
            }
        }
        val preservedStartTime = currentState.startTime
        val preservedSkipped = currentState.skipped

        setRefreshing(true)
        try {
            val updatedExercise = currentExercise.copy(equipmentId = equipmentId)
            val updatedWorkoutComponents = updateWorkoutComponentsRecursively(
                _selectedWorkout.value.workoutComponents,
                currentExercise,
                updatedExercise
            )
            val updatedWorkout = _selectedWorkout.value.copy(workoutComponents = updatedWorkoutComponents)
            val editIntent = WatchWorkoutDefinitionEditIntent.equipment(
                workout = updatedWorkout,
                exercise = currentExercise,
                newEquipmentId = equipmentId,
            )
            val appliedEdit = workoutStore.applyWatchWorkoutDefinitionEditLocally(editIntent)
            val updatedWorkoutStore = when (appliedEdit) {
                is WatchWorkoutDefinitionEditResult.Applied -> appliedEdit.workoutStore
                is WatchWorkoutDefinitionEditResult.AlreadyApplied -> appliedEdit.workoutStore
                is WatchWorkoutDefinitionEditResult.Rejected -> {
                    Log.e(
                        TAG,
                        "Rejected equipment definition edit: ${appliedEdit.reason}",
                    )
                    onWorkoutDefinitionPersistRejected(appliedEdit.reason)
                    return false
                }
            }

            _selectedWorkout.value = updatedWorkout
            updateWorkoutStore(updatedWorkoutStore)
            initializeExercisesMaps(updatedWorkout)
            workoutStoreRepository.saveWorkoutStore(updatedWorkoutStore)
            onWorkoutDefinitionChanged(updatedWorkoutStore, editIntent)

            val workoutSequence = generateWorkoutStates()
            if (workoutSequence.isEmpty()) {
                Log.w(TAG, "Skipping equipment-change rebuild: workout has no executable states")
                return false
            }
            val initialMachine = initializeStateMachine(workoutSequence, 0)
            populateNextStateForRest(initialMachine)

            val targetIndex = workoutRefreshService.findTargetIndex(
                allStates = initialMachine.allStates,
                request = refreshRequest
            )
            val repositionIndex = if (targetIndex >= 0) {
                targetIndex
            } else {
                oldMachine.currentIndex.coerceIn(0, initialMachine.allStates.lastIndex)
            }

            val adjustedWorkoutSequence = WorkoutStateSequenceOps.mapSequenceStatesIndexed(workoutSequence) { index, state ->
                if (index < repositionIndex || state.exerciseIdOrNull() != exerciseId) {
                    return@mapSequenceStatesIndexed state
                }

                when (state) {
                    is WorkoutState.Set -> state.copy(
                        equipmentId = equipmentId,
                        plateChangeResult = null
                    )
                    is WorkoutState.CalibrationLoadSelection -> state.copy(equipmentId = equipmentId)
                    else -> state
                }
            }

            var rebuiltMachine = initializeStateMachine(adjustedWorkoutSequence, repositionIndex)
            populateNextStateForRest(rebuiltMachine)

            val rebuiltCurrentState = rebuiltMachine.currentState as? WorkoutState.Set
            if (rebuiltCurrentState != null &&
                rebuiltCurrentState.exerciseId == exerciseId &&
                rebuiltCurrentState.set.id == currentState.set.id
            ) {
                val adjustedCurrentState = rebuiltCurrentState.copy(
                    equipmentId = equipmentId,
                    plateChangeResult = null
                )
                adjustedCurrentState.currentSetData = preservedSetData
                adjustedCurrentState.startTime = preservedStartTime
                adjustedCurrentState.skipped = preservedSkipped
                rebuiltMachine = rebuiltMachine.updateCurrentState(adjustedCurrentState)
            }

            stateMachine = rebuiltMachine
            populateNextStateSets()
            updateStateFlowsFromMachine()
            rebuildScreenState()
            recalculatePlatesForCurrentExerciseAfterRecoveryIfNeeded()
            return true
        } finally {
            setRefreshing(false)
        }
    }

    fun addNewSetStandard() {
        if (_workoutState.value !is WorkoutState.Set) return
        val currentState = _workoutState.value as WorkoutState.Set

        val currentSetIndex =
            exercisesById[currentState.exerciseId]!!.sets.indexOf(currentState.set)
        val currentExercise = exercisesById[currentState.exerciseId]!!

        val newSets = currentExercise.sets.toMutableList()
        val newRestSet = RestSet(UUID.randomUUID(), 90)
        newSets.add(currentSetIndex + 1, newRestSet)
        val newSet = getNewSet(currentState.set)
        newSets.add(currentSetIndex + 2, newSet)

        val updatedExercise = currentExercise.copy(sets = newSets)
        updateWorkout(currentExercise, updatedExercise)

        RefreshAndGoToNextState()
    }

    fun addNewRest() {
        if (_workoutState.value !is WorkoutState.Set) return
        val currentState = _workoutState.value as WorkoutState.Set

        val currentSetIndex =
            exercisesById[currentState.exerciseId]!!.sets.indexOf(currentState.set)
        val currentExercise = exercisesById[currentState.exerciseId]!!

        val newSets = currentExercise.sets.toMutableList()
        val newRestSet = RestSet(UUID.randomUUID(), 90)
        newSets.add(currentSetIndex + 1, newRestSet)

        val updatedExercise = currentExercise.copy(sets = newSets)
        updateWorkout(currentExercise, updatedExercise)

        RefreshAndGoToNextState()
    }

    fun addNewRestPauseSet() {
        if (_workoutState.value !is WorkoutState.Set) return
        val currentState = _workoutState.value as WorkoutState.Set
        if (currentState.set !is BodyWeightSet && currentState.set !is WeightSet) return

        val currentSetIndex =
            exercisesById[currentState.exerciseId]!!.sets.indexOf(currentState.set)
        val currentExercise = exercisesById[currentState.exerciseId]!!

        val newSets = currentExercise.sets.toMutableList()
        val newRestSet = RestSet(UUID.randomUUID(), 30, SetSubCategory.RestPauseSet)

        newSets.add(currentSetIndex + 1, newRestSet)
        val newSet = when (val new = getNewSet(currentState.set)) {
            is BodyWeightSet -> new.copy(reps = 3, subCategory = SetSubCategory.RestPauseSet)
            is WeightSet -> new.copy(reps = 3, subCategory = SetSubCategory.RestPauseSet)
            else -> throw IllegalArgumentException("Unknown set type")
        }
        newSets.add(currentSetIndex + 2, newSet)

        val updatedExercise = currentExercise.copy(sets = newSets)
        updateWorkout(currentExercise, updatedExercise)

        RefreshAndGoToNextState()
    }

    protected fun RefreshAndGoToNextState() {
        val refreshRequest = workoutRefreshService.createRefreshRequest(
            isRefreshing = _isRefreshing.value,
            currentState = _workoutState.value,
            oldHistory = stateMachine?.history ?: emptyList()
        ) ?: return

        launchIO {
            setRefreshing(true)

            try {
                val workoutSequence = generateWorkoutStates()
                if (workoutSequence.isEmpty()) {
                    Log.w(TAG, "Skipping refresh: workout has no executable states")
                    return@launchIO
                }
            
                // Initialize new state machine starting at the beginning
                var newMachine = initializeStateMachine(workoutSequence, 0)
                // Populate nextState for Rest states
                populateNextStateForRest(newMachine)
            
                val targetIndex = workoutRefreshService.findTargetIndex(
                    allStates = newMachine.allStates,
                    request = refreshRequest
                )
            
                // If we found the target, reposition and advance one step
                if (targetIndex >= 0) {
                    newMachine = workoutRefreshService.repositionToNextStateAfterTarget(
                        workoutSequence = workoutSequence,
                        targetIndex = targetIndex
                    )
                }
            
                stateMachine = newMachine
                // Populate setStates from allWorkoutStates
                populateNextStateSets()
                updateStateFlowsFromMachine()

                rebuildScreenState()
            } finally {
                setRefreshing(false)
            }
        }
    }

    /**
     * Persists the session and, when [isDone], runs the single completion finalization.
     *
     * Non-final pushes keep their historical behavior: the caller's [onEnd] runs after the
     * snapshot is stored.
     *
     * Final pushes are session-keyed and single-flight. The completion screen does not wait
     * for them to reach Completed; it observes [completionPushState] instead. A request made
     * while an attempt is already running (or already succeeded) for the same session is
     * ignored rather than queued, and a stale attempt can never publish over a newer one.
     */
    open fun pushAndStoreWorkoutData(
        isDone: Boolean,
        context: Context? = null,
        forceNotSend: Boolean = false,
        endReason: WorkoutSessionEndReason = WorkoutSessionEndReason.COMPLETED,
        preferredHistoryId: UUID? = null,
        onEnd: suspend () -> Unit = {}
    ) {
        if (isDone) {
            val sessionStart = startWorkoutTime
                ?: (_workoutState.value as? WorkoutState.Completed)?.startWorkoutTime
            val attempt = completionPushTracker.register(
                sessionStart = sessionStart,
                preferredHistoryId = preferredHistoryId ?: currentWorkoutHistory?.id,
            ) ?: return
            pendingCompletionEndReason = endReason
            launchCompletionPushAttempt(
                attempt = attempt,
                completionEndTime = resolveCompletionEndTimeForPersistence(),
                onEnd = onEnd,
            )
            return
        }

        launchIO {
            sessionLifecycleMutex.withLock {
                workoutPersistenceMutex.withLock {
                    storeSetDataJob.get()?.join()
                    val snapshot = capturePushWorkoutDataSnapshot(endReason) ?: return@withLock
                    val workoutHistoryForThisPush = workoutPersistenceCoordinator.pushWorkoutData(
                        snapshot = snapshot,
                        isDone = false,
                        updateWorkoutStore = ::updateWorkoutStore
                    )
                    withContext(dispatchers.main) {
                        currentWorkoutHistory = workoutHistoryForThisPush
                        // The first push creates the history row the resume record points at.
                        persistPhoneSessionPosition()
                    }
                }
            }
            // Run the continuation after releasing the lifecycle fence so platforms can start or
            // resume another session from it without deadlocking on the same mutex.
            withContext(dispatchers.main) { onEnd() }
        }
    }

    /**
     * Resolves the end time a final save must record.
     *
     * The final set requests its completion push before [goToNextState] publishes
     * [WorkoutState.Completed], so no completed state exists yet on that first request.
     * Capturing the end time here and reusing it for every attempt keeps a delayed retry
     * from turning the waiting time into workout duration. Once the completed state is
     * available its authoritative end time wins.
     */
    private fun resolveCompletionEndTimeForPersistence(): LocalDateTime {
        val completedEndTime = (_workoutState.value as? WorkoutState.Completed)?.endWorkoutTime
        if (completedEndTime != null) {
            completionEndTime = completedEndTime
            return completedEndTime
        }
        return completionEndTime ?: LocalDateTime.now().also { completionEndTime = it }
    }

    private fun launchCompletionPushAttempt(
        attempt: CompletionAttempt,
        completionEndTime: LocalDateTime,
        onEnd: suspend () -> Unit
    ) {
        launchIO {
            var published: CompletionPushState.Succeeded? = null
            try {
                published = sessionLifecycleMutex.withLock {
                    // A reset may have happened while this job was queued. Never touch the new
                    // session's shared stores once its attempt is no longer current.
                    if (!completionPushTracker.isCurrent(attempt)) return@withLock null
                    workoutPersistenceMutex.withLock {
                        storeSetDataJob.get()?.join()
                        if (!completionPushTracker.isCurrent(attempt)) return@withLock null
                        val snapshot = capturePushWorkoutDataSnapshot(
                            endReason = resolveCompletionEndReasonForPersistence(),
                            startWorkoutTimeOverride = attempt.sessionStart,
                            preferredHistoryId = attempt.historyId,
                            capturedAtOverride = completionEndTime,
                        )
                        if (snapshot == null) {
                            Log.e(TAG, "Completion push ${attempt.attemptId} had no snapshot")
                            completionPushTracker.fail(attempt)
                            return@withLock null
                        }
                        if (!completionPushTracker.isCurrent(attempt)) return@withLock null
                        val workoutHistoryForThisPush = workoutPersistenceCoordinator.pushWorkoutData(
                            snapshot = snapshot,
                            isDone = true,
                            updateWorkoutStore = ::updateWorkoutStore
                        )
                        withContext(NonCancellable + dispatchers.main) {
                            // Publish success first: only an accepted attempt may rebind the
                            // session's history identity and clear its recovery record.
                            val result = completionPushTracker.succeed(attempt, workoutHistoryForThisPush.id)
                            if (result != null) {
                                currentWorkoutHistory = workoutHistoryForThisPush
                                pendingCompletionEndReason = workoutHistoryForThisPush.endReason
                                workoutRecordMutex.withLock {
                                    _workoutRecord = null
                                    _hasWorkoutRecord.value = false
                                    _workoutResumeInfo.value = null
                                }
                                _completionPushCompleted.value = true
                            } else {
                                Log.w(
                                    TAG,
                                    "Completion push ${attempt.attemptId} finished after the session was reset; " +
                                        "row ${workoutHistoryForThisPush.id} was stored but is not bound to the new session"
                                )
                            }
                            result
                        }
                    }
                }
                val accepted = published
                if (accepted != null) {
                    withContext(dispatchers.main) { onEnd() }
                }
            } catch (cancellation: CancellationException) {
                throw cancellation
            } catch (error: Exception) {
                Log.e(TAG, "Completion push ${attempt.attemptId} failed", error)
                completionPushTracker.fail(attempt)
            }
        }
    }

    private suspend fun capturePushWorkoutDataSnapshot(
        endReason: WorkoutSessionEndReason,
        startWorkoutTimeOverride: LocalDateTime? = null,
        preferredHistoryId: UUID? = null,
        capturedAtOverride: LocalDateTime? = null,
    ) = workoutPersistenceCoordinator.capturePushWorkoutDataSnapshot(
        startWorkoutTime = startWorkoutTimeOverride ?: startWorkoutTime,
        selectedWorkout = selectedWorkout.value,
        currentWorkoutHistory = currentWorkoutHistory,
        runningResults = pendingRunningResults.values.toList(),
        endReason = endReason,
        heartBeatRecords = beatsFor(_activeHeartRateSource.value).toList(),
        ibiRecords = ibisFor(_activeHeartRateSource.value).toList(),
        restRmssdMs = completedRestRmssdMs.takeIf { it.isNotEmpty() }?.average(),
        restSdnnMs = completedRestSdnnMs.takeIf { it.isNotEmpty() }?.average(),
        heartRateSource = _activeHeartRateSource.value.name,
        heartRateStreams = heartRateStreamSnapshot(),
        heartRateStreamTimes = heartRateStreamTimesSnapshot(),
        heartRateStreamsStartEpochMs = heartRateStreamsStartEpochMs(),
        cyclingPowerSamples = cyclingPowerSamples.toList(),
        progressionByExerciseId = exerciseProgressionByExerciseId.toMap(),
        comparisonBaselineByExerciseId = exercisesById.keys.associateWith { exerciseId ->
            getProgressionComparisonBaselineSets(exerciseId).orEmpty()
        },
        preferredHistoryId = preferredHistoryId,
        capturedAtOverride = capturedAtOverride,
    )

    fun recordRunningResult(result: RunningResult) {
        pendingRunningResults[result.exerciseId] = result
        currentWorkoutHistory = currentWorkoutHistory?.let { history ->
            history.copy(
                runningResults = (history.runningResults + result)
                    .associateBy { it.exerciseId }
                    .values
                    .toList(),
                version = history.version.inc(),
            )
        }
    }

    fun resolveCompletionEndReasonForPersistence(): WorkoutSessionEndReason {
        return currentWorkoutHistory
            ?.takeIf { it.isDone }
            ?.endReason
            ?: pendingCompletionEndReason
    }

    fun clearCompletionPushCompleted() {
        _completionPushCompleted.value = false
    }

    fun storeSetData() {
        enqueueHistorySnapshot()
    }

    @Synchronized
    private fun enqueueHistorySnapshot(): Job {
        val snapshot = workoutPersistenceCoordinator.captureSetHistorySnapshot(
            currentState = _workoutState.value,
            exercisesById = exercisesById,
            supersetIdByExerciseId = supersetIdByExerciseId,
            exercisesBySupersetId = exercisesBySupersetId
        )
        val restSnapshot = workoutPersistenceCoordinator.captureRestHistorySnapshot(
            currentState = _workoutState.value,
            exercisesById = exercisesById
        )
        val previousJob = storeSetDataJob.get()
        val newJob = launchIO {
            previousJob?.join()
            snapshot?.let { workoutPersistenceCoordinator.upsertSetHistorySnapshot(it) }
            restSnapshot?.let { workoutPersistenceCoordinator.upsertRestHistorySnapshot(it) }
        }
        storeSetDataJob.set(newJob)
        // The previous writer can finish while the final set is being queued.
        // Never clear the newer job that completion must await.
        newJob.invokeOnCompletion { storeSetDataJob.compareAndSet(newJob, null) }
        return newJob
    }

    inline fun <reified T : SetData> getExecutedSetsDataByExerciseIdAndTakePriorToSetId(
        exerciseId: UUID,
        setId: UUID
    ): List<T> {
        // Take a snapshot (immutable from StateFlow)
        val snapshot = executedSetsHistory
        return snapshot
            .filter { it.exerciseId == exerciseId }
            .takeWhile { it.setId != setId }
            .mapNotNull { it.setData as? T }
    }

    inline fun <reified T : SetData> getHistoricalSetsDataByExerciseId(exerciseId: UUID): List<T> {
        if (!latestSetHistoriesByExerciseId.containsKey(exerciseId)) return emptyList()
        return latestSetHistoriesByExerciseId[exerciseId]!!.filter { it.setData is T }
            .map { it.setData as T }
    }

    protected suspend fun generateWorkoutStates() : List<WorkoutStateSequenceItem> {
        val workoutComponents = selectedWorkout.value.workoutComponents.filter { it.enabled }
        return WorkoutSequenceAssembler.assemble(
            components = workoutComponents,
            exerciseChildItems = { exercise, priorExercises ->
                addStatesFromExercise(exercise, priorExercises)
            },
            restItem = { rest, index ->
                WorkoutStateSequenceItem.RestBetweenExercises(
                    WorkoutState.Rest(
                        set = RestSet(rest.id, rest.timeInSeconds),
                        order = index.toUInt(),
                        currentSetDataState = mutableStateOf(
                            initializeSetData(RestSet(rest.id, rest.timeInSeconds))
                        )
                    )
                )
            },
            assembleSupersetStates = { superset, queues ->
                workoutSupersetAssemblyService.assembleSupersetChildStates(
                    superset = superset,
                    queues = queues
                )
            },
        )
    }

    /**
     * Populates setStates from allWorkoutStates (extracted from state machine).
     * This maintains the setStates list for backward compatibility.
     */
    internal fun populateNextStateSets() {
        setStates.clear()
        // Use allStates which is already flattened and in correct order
        allWorkoutStates.filterIsInstance<WorkoutState.Set>().forEach { 
            setStates.addLast(it) 
        }
    }

    /**
     * Populates nextState for all Rest states in the sequence.
     * For each Rest at index i, sets rest.nextState = allStates.getOrNull(i + 1).
     */
    internal fun populateNextStateForRest(machine: WorkoutStateMachine) {
        WorkoutStateEditor.populateRestNextState(machine)
    }

    /**
     * Returns the first WorkoutState.Set in the flattened state list after the current index.
     * Used when the next state is not a Set (e.g. CalibrationLoadSelection) but a component needs a Set.
     */
    fun getFirstSetStateAfterCurrent(): WorkoutState.Set? {
        val machine = stateMachine ?: return null
        val idx = machine.currentIndex
        val states = machine.allStates
        return states.drop(idx + 1).firstOrNull { it is WorkoutState.Set } as? WorkoutState.Set
    }

    protected fun getPlateChangeResults(
        exercise: Exercise,
        exerciseSets: List<Set>,
        equipment: WeightLoadedEquipment?,
        initialSetup: List<Double> = emptyList()
    ): List<PlateCalculator.Companion.PlateChangeResult> {
        val plateChangeResults = mutableListOf<PlateCalculator.Companion.PlateChangeResult>()

        if (equipment is Barbell && (exercise.exerciseType == ExerciseType.WEIGHT || exercise.exerciseType == ExerciseType.BODY_WEIGHT)) {
            val relativeBodyWeight = if (exercise.exerciseType == ExerciseType.BODY_WEIGHT) {
                bodyWeight.value * (exercise.bodyWeightPercentage!! / 100)
            } else {
                0.0
            }

            val setWeights = mutableListOf<Double>()
            for (set in exerciseSets) {
                when (set) {
                    is WeightSet -> {
                        setWeights.add(set.weight)
                    }
                    is BodyWeightSet -> {
                        val totalWeight = relativeBodyWeight + set.additionalWeight
                        setWeights.add(totalWeight)
                    }
                    else -> {
                        // Skip non-weight sets
                    }
                }
            }

            if (setWeights.isNotEmpty()) {
                val plateWeights = equipment.availablePlates.map { it.weight }.toList()

                try {
                    val results = PlateCalculator.calculatePlateChanges(
                        plateWeights,
                        setWeights,
                        equipment.barWeight,
                        initialSetup,
                    )

                    plateChangeResults.addAll(results)
                } catch (e: Exception) {
                    Log.e(TAG, "Error calculating plate changes", e)
                }
            }
        }

        return plateChangeResults
    }

    internal fun getPlateChangeResults(
        weights: List<Double>,
        equipment: Barbell,
        initialSetup: List<Double> = emptyList()
    ): List<PlateCalculator.Companion.PlateChangeResult> {
        val plateWeights = equipment.availablePlates.map { it.weight }.toList()

        return try {
            PlateCalculator.calculatePlateChanges(
                plateWeights,
                weights,
                equipment.barWeight,
                initialSetup,
            )
        } catch (e: Exception) {
            Log.e(TAG, "Error calculating plate changes", e)
            emptyList()
        }
    }

    fun getLoadedPlateRouteOptionsForCurrentSet():
        List<PlateCalculator.Companion.StartingPlateRouteOption> {
        val machine = stateMachine ?: return emptyList()
        val currentState = machine.currentState as? WorkoutState.Set ?: return emptyList()
        val plateChangeResult = currentState.plateChangeResult ?: return emptyList()
        val equipment = currentState.equipmentId?.let(::getEquipmentById) as? Barbell
            ?: return emptyList()
        val exercise = exercisesById[currentState.exerciseId] ?: return emptyList()
        val remainingStates = WorkoutStateQueries.remainingSetStatesForExercise(
            machine = machine,
            fromIndexInclusive = machine.currentIndex,
            exerciseId = currentState.exerciseId,
        )
        val remainingWeights = remainingStates.mapNotNull { state ->
            plateTargetWeightForState(state, exercise)
        }
        if (remainingWeights.size != remainingStates.size) return emptyList()

        return PlateCalculator.calculateStartingPlateRouteOptions(
            availablePlates = equipment.availablePlates.map { it.weight },
            startingWeight = plateChangeResult.change.from,
            targetWeights = remainingWeights,
            barWeight = equipment.barWeight,
        )
    }

    fun selectLoadedPlateConfiguration(startingPlates: List<Double>): Job = launchDefault {
        val machine = stateMachine ?: return@launchDefault
        val currentState = machine.currentState as? WorkoutState.Set ?: return@launchDefault
        val normalizedStartingPlates = startingPlates.sortedDescending()
        val selectedRoute = getLoadedPlateRouteOptionsForCurrentSet().firstOrNull { option ->
            option.startingPlates == normalizedStartingPlates
        } ?: return@launchDefault
        val remainingStates = WorkoutStateQueries.remainingSetStatesForExercise(
            machine = machine,
            fromIndexInclusive = machine.currentIndex,
            exerciseId = currentState.exerciseId,
        )
        if (selectedRoute.plateChangeResults.size != remainingStates.size) return@launchDefault

        _isPlateRecalculationInProgress.value = true
        try {
            withContext(dispatchers.main) {
                val replacements = remainingStates.mapIndexed { index, state ->
                    val replacement = state.copy(
                        plateChangeResult = selectedRoute.plateChangeResults[index],
                        loadedPlateConfigurationOverride = if (index == 0) {
                            normalizedStartingPlates
                        } else {
                            null
                        },
                    )
                    (WorkoutStateQueries.stateSetId(state) ?: state.set.id) to replacement
                }.toMap()
                replaceSetStatesAndRefreshRestReferences(machine, replacements)
            }
        } finally {
            _isPlateRecalculationInProgress.value = false
        }
    }

    private fun plateTargetWeightForState(
        state: WorkoutState.Set,
        exercise: Exercise,
    ): Double? = when (val set = state.set) {
        is WeightSet -> (state.currentSetData as? WeightSetData)?.actualWeight ?: set.weight
        is BodyWeightSet -> {
            val relativeBodyWeight = bodyWeight.value * ((exercise.bodyWeightPercentage ?: 0.0) / 100)
            relativeBodyWeight + set.additionalWeight
        }
        else -> null
    }

    /**
     * Returns [ExerciseChildItem] list for an exercise: calibration blocks when [Exercise.requiresLoadCalibration],
     * otherwise [ExerciseChildItem.Normal] for each state.
     */
    protected suspend fun addStatesFromExercise(
        exercise: Exercise,
        priorExercises: List<Exercise> = emptyList(),
    ): List<ExerciseChildItem> {
        if (!WorkoutExecutableSets.hasExecutableWorkSet(exercise)) return emptyList()

        val childItems = mutableListOf<ExerciseChildItem>()
        val hasCalibration = exercise.requiresLoadCalibration &&
            exercise.loadHistoryPolicy != LoadHistoryPolicy.PRESCRIBED_WEIGHT &&
            (exercise.exerciseType == ExerciseType.WEIGHT ||
                (exercise.exerciseType == ExerciseType.BODY_WEIGHT && exercise.equipmentId != null))
        val loadBlockStates = mutableListOf<WorkoutState>()
        val calibrationExecBlockStates = mutableListOf<WorkoutState>()

        val progressionData =
            if (exerciseProgressionByExerciseId.containsKey(exercise.id)) exerciseProgressionByExerciseId[exercise.id] else null

        val exerciseProgression = progressionData?.first
        val progressionState = progressionData?.second

        val equipment = exercise.equipmentId?.let { equipmentId -> getEquipmentById(equipmentId) }

        val exerciseInfo = exerciseInfoDao.getExerciseInfoById(exercise.id)
        val exerciseAllSets = workoutSetPreparationService.prepareExerciseSets(
            exercise = exercise,
            priorExercises = priorExercises,
            equipment = equipment,
            bodyWeightKg = bodyWeight.value,
            getAvailableTotals = ::getCachedAvailableTotals,
        )

        val plateChangeResults = getPlateChangeResults(exercise, exerciseAllSets, equipment)

        val weightSets = exerciseAllSets.filterIsInstance<WeightSet>()

        val isUnilateralExercise = workoutSetStateFactory.isUnilateralExercise(exercise)

        val workSetIndices = exerciseAllSets.indices.filter { i ->
            val s = exerciseAllSets[i]
            s !is RestSet &&
                !workoutSetStateFactory.isWarmupSet(s) &&
                !workoutSetStateFactory.isCalibrationSet(s)
        }
        val lastWorkSetIndex = workSetIndices.lastOrNull()

        for ((index, set) in exerciseAllSets.withIndex()) {
            if (set is RestSet) {
                val restState = WorkoutState.Rest(
                    set = set,
                    order = index.toUInt(),
                    currentSetDataState = mutableStateOf(initializeSetData(set)),
                    exerciseId = exercise.id
                )
                childItems.add(ExerciseChildItem.Normal(restState))
            } else {
                var currentSetData = initializeSetData(set)

                if (currentSetData is BodyWeightSetData) {
                    val percentage = exercise.bodyWeightPercentage!!
                    currentSetData =
                        currentSetData.copy(
                            relativeBodyWeightInKg = bodyWeight.value * (percentage / 100),
                            bodyWeightPercentageSnapshot = percentage
                        )
                    currentSetData =
                        currentSetData.copy(volume = currentSetData.calculateVolume())
                } else if (currentSetData is WeightSetData) {
                    currentSetData =
                        currentSetData.copy(volume = currentSetData.calculateVolume())
                }

                var historicalSetData: SetData? = null
                val baselineSet = getProgressionComparisonBaselineSet(exercise.id, set.id)
                if (baselineSet != null) {
                    historicalSetData = buildProgressionComparisonBaselineSetData(exercise, baselineSet)
                }

                val historySet = latestSetHistoryMap[SetKey(exercise.id, set.id)]

                if (historySet != null) {
                    val historySetData = historySet.setData
                    val isRecurringHistory = exercise.recurringExerciseId != null
                    if (isRecurringHistory) {
                        historicalSetData = historySetData
                        if (
                            exercise.loadHistoryPolicy == LoadHistoryPolicy.LAST_WORKING_LOAD &&
                            exerciseProgression == null && !exercise.requiresLoadCalibration
                        ) {
                            currentSetData = currentSetData.withLastWorkingLoad(set, historySet) ?: currentSetData
                        }
                    } else if (
                        exercise.loadHistoryPolicy != LoadHistoryPolicy.PRESCRIBED_WEIGHT &&
                        set.shouldReapplyHistoryToSet &&
                        isSetDataValid(set, historySetData) &&
                        exerciseProgression == null
                    ) {
                        currentSetData = resetTimeSetProgressForNewSession(copySetData(historySetData))
                        historicalSetData = historySet.setData
                    } else if (baselineSet == null && isSetDataValid(set, historySetData)) {
                        historicalSetData = historySet.setData
                    }
                }
                val previousSetData = copySetData(currentSetData)

                val weightSetIndex = weightSets.indexOf(set)
                val plateChangeResult = plateChangeResults.getOrNull(weightSetIndex)

                val isWarmupSet = workoutSetStateFactory.isWarmupSet(set)
                val isCalibrationSet = workoutSetStateFactory.isCalibrationSet(set)
                val isCalibrationManagedWorkSet = hasCalibration && when (set) {
                    is WeightSet -> set.subCategory == SetSubCategory.CalibrationPendingSet
                    is BodyWeightSet -> set.subCategory == SetSubCategory.CalibrationPendingSet
                    else -> false
                }
                
                // For calibration sets: add CalibrationLoadSelection only.
                // Calibration execution state is inserted after load confirmation (and after generated warmups).
                if (isCalibrationSet && hasCalibration) {
                    loadBlockStates.add(
                        workoutSetStateFactory.buildCalibrationLoadSelectionState(
                            exercise = exercise,
                            set = set,
                            setIndex = index,
                            previousSetData = previousSetData,
                            currentSetData = currentSetData,
                            bodyWeightKg = bodyWeight.value,
                            isUnilateral = isUnilateralExercise,
                            getEquipmentById = ::getEquipmentById
                        )
                    )
                } else if (isCalibrationSet) {
                    // Calibration set but no hasCalibration (shouldn't happen) ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÂ¢Ã¢â€šÂ¬Ã…â€œ treat as normal
                    val setState = workoutSetStateFactory.buildWorkoutSetState(
                        exercise = exercise,
                        set = set,
                        setIndex = index,
                        previousSetData = previousSetData,
                        currentSetData = currentSetData,
                        historicalSetData = historicalSetData,
                        historySet = historySet,
                        plateChangeResult = plateChangeResult,
                        exerciseInfo = exerciseInfo,
                        progressionState = progressionState,
                        isWarmupSet = isWarmupSet,
                        bodyWeightKg = bodyWeight.value,
                        isUnilateral = isUnilateralExercise,
                        isCalibrationSet = true,
                        isCalibrationManagedWorkSet = false,
                        isAutoRegulationWorkSet = false,
                        getEquipmentById = ::getEquipmentById
                    )
                    childItems.add(ExerciseChildItem.Normal(setState))
                } else {
                    val isAutoRegulationWorkSet = exercise.loadHistoryPolicy != LoadHistoryPolicy.PRESCRIBED_WEIGHT &&
                        exercise.progressionMode == ProgressionMode.AUTO_REGULATION &&
                        index in workSetIndices &&
                        lastWorkSetIndex != null &&
                        index != lastWorkSetIndex
                    val setState = workoutSetStateFactory.buildWorkoutSetState(
                        exercise = exercise,
                        set = set,
                        setIndex = index,
                        previousSetData = previousSetData,
                        currentSetData = currentSetData,
                        historicalSetData = historicalSetData,
                        historySet = historySet,
                        plateChangeResult = plateChangeResult,
                        exerciseInfo = exerciseInfo,
                        progressionState = progressionState,
                        isWarmupSet = isWarmupSet,
                        bodyWeightKg = bodyWeight.value,
                        isUnilateral = isUnilateralExercise,
                        isCalibrationSet = false,
                        isCalibrationManagedWorkSet = isCalibrationManagedWorkSet,
                        isAutoRegulationWorkSet = isAutoRegulationWorkSet,
                        getEquipmentById = ::getEquipmentById
                    )

                    val unilateralBlock = if (isUnilateralExercise) {
                        workoutSetStateFactory.buildUnilateralSetBlock(exercise, setState, index)
                    } else {
                        null
                    }

                    if (unilateralBlock != null) {
                        childItems.add(unilateralBlock)
                    } else {
                        childItems.add(ExerciseChildItem.Normal(setState))
                    }
                }
            }
        }

        return if (hasCalibration && loadBlockStates.isNotEmpty()) {
            listOf(
                ExerciseChildItem.LoadSelectionBlock(loadBlockStates),
                ExerciseChildItem.CalibrationExecutionBlock(calibrationExecBlockStates)
            ) + childItems
        } else {
            childItems
        }
    }

    fun setWorkoutStart() {
        structuredSessionCalories.reset()
        _structuredSessionCaloriesKcal.intValue = 0
        val startTime = LocalDateTime.now()
        startWorkoutTime = startTime
        if (stateMachine != null) updateStateFlowsFromMachine()
        // The first state can be a calibration/auto-regulation selection screen, which has no
        // screen-level dimming effect. Derive dimming from the state the machine now owns so a
        // freshly started session honours the gate before any navigation happens.
        reEvaluateDimmingForCurrentState()
        rebuildScreenState()
        // Persist and sync a baseline unfinished workout immediately so process-death recovery
        // and cross-device resume can discover an incomplete workout before the first completed set.
        pushAndStoreWorkoutData(isDone = false, context = null, forceNotSend = false)
    }

    /**
     * Non-mutating description of what [goToNextState] will do from a machine snapshot.
     * It carries every value the transition needs, so prediction and application cannot
     * disagree while both observe the same snapshot.
     */
    private sealed interface NextStateTransition {
        data object Complete : NextStateTransition
        data object Advance : NextStateTransition
        data class JumpTo(val index: Int) : NextStateTransition
        data class AmrapLoop(val supersetId: UUID, val nextRound: UInt) : NextStateTransition
        data class CadenceHold(
            val holdSeconds: Int,
            val position: ContainerPosition.Superset,
            val round: UInt,
            val exerciseId: UUID,
        ) : NextStateTransition
    }

    /**
     * Single read-only decision shared by [isNextStateCompleted] and [goToNextState].
     *
     * Precedence: a live AMRAP loop first, then the rotating-EMOM slot decision, then
     * terminal completion, and finally an ordinary advance.
     *
     * The rotating cadence branch runs before the terminal-index check because the
     * flattened list is stored in member order, not slot order. With a non-identity
     * [SupersetCadenceMode.MEMBER] rotation the flattened last index can belong to an
     * earlier logical slot than the last one, so `currentIndex >= allStates.lastIndex`
     * cannot decide "workout finished" for these blocks. Slot N+1 is the only authority.
     */
    private fun planNextStateTransition(machine: WorkoutStateMachine): NextStateTransition {
        findAmrapLoopTarget(machine)?.let { (supersetId, nextRound) ->
            return NextStateTransition.AmrapLoop(supersetId, nextRound)
        }
        if (!isAdvancingPastSuperset) {
            planMemberCadenceTransition(machine)?.let { return it }
        }
        if (machine.currentIndex >= machine.allStates.lastIndex) {
            return NextStateTransition.Complete
        }
        return NextStateTransition.Advance
    }

    /**
     * Slot-aligned plan for a state inside a [SupersetCadenceMode.MEMBER] block, or null
     * when rotating cadence does not own this transition.
     *
     * Traversal authority: [onSupersetSlotBoundary] walks `slot -> slot + 1` through
     * `findSupersetSetIndexForSlot`, so a shuffled rotation can move to a *lower* flat
     * index and the flat neighbours are not execution order. This plans the same slot
     * step for [goToNextState], so a held rest either enters the next member or, at the
     * last slot, leaves the block instead of repeating an already-executed member.
     */
    private fun planMemberCadenceTransition(
        machine: WorkoutStateMachine
    ): NextStateTransition? {
        val supersetId = machine.getCurrentSupersetContainer()?.supersetId ?: return null
        val superset = getSupersetById(supersetId) ?: return null
        if (superset.cadenceMode != SupersetCadenceMode.MEMBER) return null
        val order = rotationOrderOf(supersetId)
        val slot = machine.findSupersetSlotOfIndex(supersetId, machine.currentIndex, order)
            ?: return null
        val current = machine.currentState
        // Only work sets and rests belong to a slot step. Calibration/RIR/selection states
        // inserted around a set keep their own transition and must not be jumped over.
        val workSet = current as? WorkoutState.Set
        val isRest = current is WorkoutState.Rest && !current.isIntraSetRest
        val isSlotWorkSet = workSet != null && !workSet.isWarmupSet && !workSet.isCalibrationSet
        if (!isSlotWorkSet && !isRest) return null

        val nextSlotIndex = machine.findSupersetSetIndexForSlot(supersetId, slot + 1, order)
        if (nextSlotIndex == null) {
            // Last logical slot for any permutation. Any flat states after currentIndex are
            // members/holds already consumed in slot order, so stepping to `currentIndex + 1`
            // would repeat work. Leave the block: complete only when nothing follows it.
            val range = machine.getSupersetFlatRange(supersetId) ?: return null
            return if (range.second >= machine.allStates.size) {
                NextStateTransition.Complete
            } else {
                NextStateTransition.JumpTo(range.second)
            }
        }

        if (workSet != null && !workSet.isWarmupSet && !workSet.isCalibrationSet) {
            val remainingMs = workoutTimerService.timerUiStates.value[supersetId]?.displayMillis
            if (remainingMs != null) {
                // cadenceHoldSeconds owns the 1 s edge: at or below it the member has
                // effectively reached the boundary and must move on instead of holding.
                val holdSeconds = machine.cadenceHoldSeconds(
                    supersetId,
                    machine.currentIndex,
                    order,
                    remainingMs.toLong()
                )
                val position = machine.getContainerAndChildIndex(machine.currentIndex)
                    as? ContainerPosition.Superset
                if (holdSeconds != null && position != null) {
                    return NextStateTransition.CadenceHold(
                        holdSeconds = holdSeconds,
                        position = position,
                        round = workSet.supersetRound ?: 1u,
                        exerciseId = workSet.exerciseId,
                    )
                }
            }
        }

        // A cadence hold belongs to the current slot: leaving it must enter the next slot.
        val currentIsCadenceHold = current is WorkoutState.Rest && current.isCadenceHold
        if (!currentIsCadenceHold && isStoredRotationOrder(order)) {
            // Stored order already equals slot order, so the ordinary flat advance (which
            // preserves scheduled rests) is the same slot step.
            return null
        }
        return NextStateTransition.JumpTo(nextSlotIndex)
    }

    private fun isStoredRotationOrder(order: List<Int>): Boolean =
        order.isEmpty() || order == order.indices.toList()

    /**
     * Checks if advancing would exit the machine sequence and transition to Completed UI state.
     * This is the same non-mutating decision [goToNextState] applies, so a rotating-EMOM hold
     * rest is predicted as "not completed" and an AMRAP loop never completes while its cap
     * timer is running.
     *
     * The result is a snapshot, not a reservation: callers may observe a different remaining
     * slot time by the time [goToNextState] runs. Keeping the prediction conservative (a live
     * hold is "not completed") means timer drift cannot cause a premature final save; the
     * transition itself always re-plans from the machine snapshot it actually applies.
     */
    fun isNextStateCompleted(): Boolean {
        val machine = stateMachine ?: return false
        return planNextStateTransition(machine) is NextStateTransition.Complete
    }

    /**
     * Rotating EMOM: after a member finishes early, park on a rest that fills the
     * remaining slot time. The cadence boundary owns the advance to the next member.
     * [plan] was computed from the same [machine] snapshot by [planNextStateTransition].
     */
    private fun insertCadenceHoldRest(
        machine: WorkoutStateMachine,
        plan: NextStateTransition.CadenceHold
    ) {
        val restSet = RestSet(UUID.randomUUID(), plan.holdSeconds)
        val holdState = WorkoutState.Rest(
            set = restSet,
            order = plan.round,
            currentSetDataState = mutableStateOf(initializeSetData(restSet)),
            exerciseId = plan.exerciseId,
            isCadenceHold = true
        )
        val updated = machine.updateSupersetChildStates(plan.position) { children ->
            children.add(plan.position.childIndex + 1, holdState)
            children
        }
        populateNextStateForRest(updated)
        stateMachine = updated.withCurrentIndex(machine.currentIndex + 1)
        updateStateFlowsFromMachine()
    }

    open fun goToNextState() {
        stopActiveTimerForCurrentState()
        advanceToNextState()
        restartCurrentRestStateForManualNavigation()
    }

    private fun advanceToNextState() {
        val machine = stateMachine ?: return
        if (_workoutState.value is WorkoutState.Preparing) {
            updateStateFlowsFromMachine()
            return
        }
        if (_workoutState.value is WorkoutState.Completed) return

        // One main-thread decision from this machine snapshot; applying it below does not
        // suspend or re-read the timer, so prediction and transition cannot diverge mid-step.
        when (val transition = planNextStateTransition(machine)) {
            is NextStateTransition.AmrapLoop -> {
                // Completing the last state of a capped amrap container while its cap is
                // still running re-presents the same round instead of advancing.
                restartAmrapRound(machine, transition.supersetId, transition.nextRound)
            }

            is NextStateTransition.CadenceHold -> {
                // Hold a rest sized to the remaining slot instead of showing the next
                // member before its slot starts.
                insertCadenceHoldRest(machine, transition)
            }

            NextStateTransition.Complete -> {
                val workoutStart = startWorkoutTime ?: LocalDateTime.now().also { startWorkoutTime = it }
                val completedState = WorkoutState.Completed(workoutStart).apply {
                    // Reuse the end time already captured by a completion push requested just
                    // before this transition, so the screen and the saved row agree.
                    endWorkoutTime = completionEndTime ?: LocalDateTime.now()
                }
                applyDerivedSignalTransition(_workoutState.value, completedState)
                _workoutState.value = completedState
                _nextWorkoutState.value = null
                _sessionPhase.value = WorkoutSessionPhase.COMPLETED
                _isHistoryEmpty.value = machine.isHistoryEmpty
                workoutTimerService.unregisterAll()
                rebuildScreenState()
            }

            is NextStateTransition.JumpTo -> {
                // Rotating cadence slot step (or superset exit): apply the index the plan
                // resolved from the slot order, never the stored neighbour.
                stateMachine = machine.withCurrentIndex(transition.index)
                updateStateFlowsFromMachine()
            }

            NextStateTransition.Advance -> {
                stateMachine = machine.next()
                updateStateFlowsFromMachine()
            }
        }
    }

    /**
     * When the current state is the last state of a capped AMRAP container whose
     * cap timer is still running, returns (supersetId, nextRound) so [goToNextState]
     * can loop the round instead of leaving the block. Null otherwise. Suppressed
     * while [advancePastSuperset] force-advances (cap expiry must cut, not loop).
     */
    private fun findAmrapLoopTarget(machine: WorkoutStateMachine): Pair<UUID, UInt>? {
        if (isAdvancingPastSuperset) return null
        val container = machine.getCurrentSupersetContainer() ?: return null
        val supersetId = container.supersetId
        val timerInfo = _activeSupersetTimer.value ?: return null
        if (timerInfo.supersetId != supersetId || timerInfo.isCadence) return null

        val superset = selectedWorkout.value.workoutComponents
            .filterIsInstance<Superset>()
            .firstOrNull { it.id == supersetId } ?: return null
        if (!superset.amrap) return null

        val range = machine.getSupersetFlatRange(supersetId) ?: return null
        if (machine.currentIndex != range.second - 1) return null
        val nextRound = (roundOfSupersetState(machine.currentState) ?: 0u) + 1u
        return supersetId to nextRound
    }

    /**
     * Re-presents the AMRAP round: resets every container state to unexecuted with
     * fresh set data, tags it with [nextRound], and jumps back to the container's
     * first state. Completed rounds remain in history via supersetRound.
     */
    private fun restartAmrapRound(machine: WorkoutStateMachine, supersetId: UUID, nextRound: UInt) {
        val range = machine.getSupersetFlatRange(supersetId) ?: return
        for (index in range.first until range.second) {
            when (val state = machine.allStates[index]) {
                is WorkoutState.Set -> {
                    state.hasBeenExecuted = false
                    state.skipped = false
                    state.startTime = null
                    state.isHistoryReplay = false
                    state.supersetRound = nextRound
                    state.currentSetData = initializeSetData(state.set)
                }
                is WorkoutState.Rest -> {
                    state.startTime = null
                    state.replay = WorkoutState.Rest.Replay.NONE
                    state.order = nextRound
                    state.currentSetData = initializeSetData(state.set)
                }
                else -> {}
            }
        }
        stateMachine = machine.withCurrentIndex(range.first)
        updateStateFlowsFromMachine()
    }

    fun completeCalibrationSet() {
        val machine = stateMachine ?: return
        val currentState = machine.currentState as? WorkoutState.Set ?: return
        
        if (currentState.isCalibrationSet) {
            // Create CalibrationRIRSelection state
            val calibrationRIRState = WorkoutState.CalibrationRIRSelection(
                exerciseId = currentState.exerciseId,
                calibrationSet = currentState.set,
                setIndex = currentState.setIndex,
                currentSetDataState = currentState.currentSetDataState,
                equipmentId = currentState.equipmentId,
                lowerBoundMaxHRPercent = currentState.lowerBoundMaxHRPercent,
                upperBoundMaxHRPercent = currentState.upperBoundMaxHRPercent,
                currentBodyWeight = currentState.currentBodyWeight
            )
            // Create Rest state after calibration RIR (session-only, 60s like warmup rest)
            val restSet = RestSet(UUID.randomUUID(), 60)
            val restState = WorkoutState.Rest(
                set = restSet,
                order = currentState.setIndex + 1u,
                currentSetDataState = mutableStateOf(initializeSetData(restSet)),
                exerciseId = currentState.exerciseId
            )
            
            // Insert CalibrationRIRSelection and Rest after current Set state in the container
            val currentFlatIndex = machine.currentIndex
            val position = machine.getContainerAndChildIndex(currentFlatIndex)
            if (position == null) return
            val updatedMachine = when (position) {
                is ContainerPosition.Exercise -> machine.updateExerciseChildItem(position) { childItem ->
                    if (childItem is ExerciseChildItem.CalibrationExecutionBlock) {
                        val newChildStates = childItem.childStates.toMutableList()
                        newChildStates.add(position.indexWithinChildItem + 1, calibrationRIRState)
                        newChildStates.add(position.indexWithinChildItem + 2, restState)
                        ExerciseChildItem.CalibrationExecutionBlock(newChildStates)
                    } else {
                        childItem
                    }
                }
                is ContainerPosition.Superset -> machine.updateSupersetChildStates(position) { updatedChildStates ->
                    updatedChildStates.add(position.childIndex + 1, calibrationRIRState)
                    updatedChildStates.add(position.childIndex + 2, restState)
                    updatedChildStates
                }
            }
            populateNextStateForRest(updatedMachine)
            stateMachine = updatedMachine.withCurrentIndex(currentFlatIndex + 1)
            updateStateFlowsFromMachine()
        }
    }

    /**
     * Handles completion of an auto-regulation work set with fully automatic load changes:
     * - at least 2 reps below min reps -> decrease subsequent work-set load by 10%
     * - at least 2 reps above max reps -> increase subsequent work-set load by 2.5%
     * - otherwise -> keep subsequent work-set load unchanged
     *
     * User is not prompted for RIR in this flow.
     */
    fun completeAutoRegulationSet() {
        val machine = stateMachine ?: return
        val currentState = machine.currentState as? WorkoutState.Set ?: return
        if (!currentState.isAutoRegulationWorkSet) return

        val exercise = exercisesById[currentState.exerciseId] ?: return
        if (exercise.loadHistoryPolicy == LoadHistoryPolicy.PRESCRIBED_WEIGHT) return
        val actualReps = when (val d = currentState.currentSetData) {
            is WeightSetData -> d.actualReps
            is BodyWeightSetData -> d.actualReps
            else -> return
        }
        val minReps = exercise.minReps
        val maxReps = exercise.maxReps

        val repsBelowMin = minReps - actualReps
        val repsAboveMax = actualReps - maxReps

        when {
            repsBelowMin >= 2 -> applyAutoRegulationRIRImmediate(rir = 0.0, adjustmentMultiplier = 0.90)
            repsAboveMax >= 2 -> applyAutoRegulationRIRImmediate(rir = 3.0, adjustmentMultiplier = 1.025)
            else -> applyAutoRegulationRIRImmediate(rir = 2.0, adjustmentMultiplier = 1.0)
        }
    }

    private fun applyAutoRegulationRIRImmediate(rir: Double, adjustmentMultiplier: Double? = null) {
        val machine = stateMachine ?: return
        val currentState = machine.currentState as? WorkoutState.Set ?: return
        if (!currentState.isAutoRegulationWorkSet) return
        val exercise = exercisesById[currentState.exerciseId] ?: return
        if (exercise.loadHistoryPolicy == LoadHistoryPolicy.PRESCRIBED_WEIGHT) return

        currentState.currentSetData = currentState.currentSetData.withRIR(rir, forAutoRegulation = true)

        launchIO {
            val selectedWorkWeight = extractWorkWeight(currentState.currentSetData)
            val adjustedWeight = adjustmentMultiplier?.let { multiplier ->
                selectedWorkWeight * multiplier
            } ?: CalibrationHelper.applyCalibrationAdjustment(selectedWorkWeight, rir, formBreaks = false)
            val equipment = currentState.equipmentId?.let { getEquipmentById(it) }
            val availableWeights = getWeightByEquipment(equipment).ifEmpty {
                equipment?.getWeightsCombinations() ?: emptySet()
            }

            val sourceSetIndexInExerciseSets = exercise.sets.indexOfFirst { it.id == currentState.set.id }
            val subsequentIndices = if (sourceSetIndexInExerciseSets < 0) null else {
                exercise.sets.indices.filter { i ->
                    i > sourceSetIndexInExerciseSets && exercise.sets[i] !is RestSet
                }.toSet()
            }

            val (updatedSets, setUpdates) = if (adjustmentMultiplier != null && adjustmentMultiplier != 1.0) {
                updateWorkSetsInExercise(
                    exercise,
                    adjustedWeight,
                    availableWeights,
                    indicesToUpdate = subsequentIndices
                )
            } else {
                exercise.sets to emptyMap()
            }
            updateWorkout(exercise, exercise.copy(sets = updatedSets))

            withContext(dispatchers.main) {
                initializeExercisesMaps(selectedWorkout.value)
                val m = stateMachine ?: return@withContext
                val sequence = m.sequenceSnapshot()
                val updatedSequence = WorkoutStateSequenceOps.mapSequenceStates(sequence) { state ->
                    applyWorkSetUpdateToState(state, currentState.exerciseId, setUpdates)
                }
                stateMachine = m.withSequence(updatedSequence, m.currentIndex)
                goToNextState()
                updateStateFlowsFromMachine()

                if (equipment is Barbell &&
                    (exercise.exerciseType == ExerciseType.WEIGHT || exercise.exerciseType == ExerciseType.BODY_WEIGHT) &&
                    subsequentIndices != null && subsequentIndices.isNotEmpty()
                ) {
                    val fromIndex = stateMachine?.currentIndex ?: return@withContext
                    val remainingStates = WorkoutStateQueries.remainingSetStatesForExercise(
                        machine = stateMachine!!,
                        fromIndexInclusive = fromIndex,
                        exerciseId = currentState.exerciseId
                    )
                    val weights = remainingStates.map { state ->
                        when (val set = state.set) {
                            is WeightSet -> set.weight
                            is BodyWeightSet ->
                                bodyWeight.value * (exercise.bodyWeightPercentage!! / 100) + set.additionalWeight
                            else -> 0.0
                        }
                    }
                    if (weights.size == remainingStates.size) {
                        recalculatePlatesForExerciseFromIndex(
                            currentState.exerciseId,
                            fromIndex,
                            weights,
                            equipment
                        )
                        stateMachine?.let { mp -> populateNextStateForRest(mp) }
                        updateStateFlowsFromMachine()
                    }
                }
            }
        }
    }

    fun undo() {
        val machine = stateMachine ?: return
        if (machine.isAtStart) return
        
        stateMachine = machine.undo()
        updateStateFlowsFromMachine()
    }

    /**
     * Navigates to the previous non-Rest state by searching backwards through allStates.
     * Skips Rest states (including RestBetweenExercises and intra-set rest).
     * Useful when going back from CalibrationLoadSelection to skip any Rest states
     * and go directly to the previous Set or other non-Rest state.
     */
    fun goToPreviousNonRestState() {
        stopActiveTimerForCurrentState()
        returnToPreviousNonRestState()
        restartCurrentRestStateForManualNavigation()
    }

    private fun returnToPreviousNonRestState() {
        val machine = stateMachine ?: return
        if (machine.isAtStart) return

        val targetIndex = machine.findPreviousNonRestIndex() ?: return

        revisitState(machine, targetIndex)
    }

    private fun revisitState(machine: WorkoutStateMachine, targetIndex: Int) {
        // Back edits completed steps; it does not undo their execution. Keep their row IDs
        // (including rests already synced to the phone) and their original time intervals.
        val states = machine.allStates
        for (index in targetIndex until machine.currentIndex) {
            when (val state = states[index]) {
                is WorkoutState.Set -> state.isHistoryReplay = true
                is WorkoutState.Rest -> {
                    val alreadyRecorded = executedRestStore.executedRests.value.any {
                        WorkoutStateQueries.matchesRestHistory(it, state.set.id, state.order, state.exerciseId)
                    }
                    // A completed timer can still have a write queued. Don't prompt for
                    // untouched rests crossed by a jump over an exercise.
                    if (alreadyRecorded || state.startTime != null || state.replay != WorkoutState.Rest.Replay.NONE) {
                        state.promptForRepeat()
                    }
                }
                else -> Unit
            }
        }
        // The interrupted step gets a fresh start on re-entry, not the time before Back.
        when (val interrupted = machine.currentState) {
            is WorkoutState.Set -> interrupted.startTime = null
            is WorkoutState.Rest -> {
                workoutTimerService.unregisterTimer(interrupted.set.id)
                interrupted.startTime = null
                if (interrupted.replay == WorkoutState.Rest.Replay.REPEATING) interrupted.promptForRepeat()
            }
            else -> Unit
        }
        stateMachine = machine.withCurrentIndex(targetIndex)
        updateStateFlowsFromMachine()
    }

    suspend fun recalculatePlatesForCurrentAndSubsequentSets(newWeight: Double) {
        // Skip if weight hasn't changed (within epsilon for floating point)
        val lastRecalculatedWeight = lastPlateRecalculationWeight
        if (lastRecalculatedWeight != null && kotlin.math.abs(newWeight - lastRecalculatedWeight) < 0.01) {
            return
        }
        lastPlateRecalculationWeight = newWeight

        _isPlateRecalculationInProgress.value = true
        try {
            val machine = stateMachine ?: return
            val currentState = machine.currentState as? WorkoutState.Set ?: return

            // Verify it's a WeightSet or BodyWeightSet
            val isWeightSet = currentState.set is WeightSet
            val isBodyWeightSet = currentState.set is BodyWeightSet
            if (!isWeightSet && !isBodyWeightSet) return

            val exercise = exercisesById[currentState.exerciseId] ?: return
            val equipment = currentState.equipmentId?.let { getEquipmentById(it) }

            // Verify equipment is Barbell
            if (equipment !is Barbell) return

            // Get all remaining sets in the exercise (current + subsequent) from machine.allStates
            val currentIndex = machine.currentIndex
            val remainingStates = WorkoutStateQueries.remainingSetStatesForExercise(
                machine = machine,
                fromIndexInclusive = currentIndex,
                exerciseId = currentState.exerciseId
            )

            if (remainingStates.isEmpty()) return

            // Build list of weights for plate calculation
            val relativeBodyWeight = if (exercise.exerciseType == ExerciseType.BODY_WEIGHT) {
                bodyWeight.value * (exercise.bodyWeightPercentage!! / 100)
            } else {
                0.0
            }

            val weights = mutableListOf<Double>()
            for ((index, state) in remainingStates.withIndex()) {
                if (index == 0) {
                    // Current set: use newWeight (already the total weight)
                    weights.add(newWeight)
                } else {
                    // Subsequent sets: calculate total weight from their Set objects
                    when (val set = state.set) {
                        is WeightSet -> {
                            weights.add(set.weight)
                        }
                        is BodyWeightSet -> {
                            val totalWeight = relativeBodyWeight + set.additionalWeight
                            weights.add(totalWeight)
                        }
                        else -> {
                            // Skip non-weight sets
                        }
                    }
                }
            }

            if (weights.isEmpty()) return

            // Determine initialPlates: the currentPlates from the previous set's plateChangeResult, or empty if this is the first set
            val initialPlates = currentState.loadedPlateConfigurationOverride
                ?: WorkoutStateQueries.previousSetStateForExercise(
                    machine = machine,
                    beforeIndexExclusive = currentIndex,
                    exerciseId = currentState.exerciseId
                )?.plateChangeResult?.currentPlates
                ?: emptyList()

            // Recalculate plateChangeResults using the new overload (on background thread)
            val plateChangeResults = withContext(dispatchers.default) {
                getPlateChangeResults(weights, equipment, initialPlates)
            }

            if (plateChangeResults.size != remainingStates.size) {
                Log.e(TAG, "Plate change results count (${plateChangeResults.size}) doesn't match remaining states count (${remainingStates.size})")
                return
            }

            // Update plateChangeResult in the sequence (on main thread)
            withContext(dispatchers.main) {
                val replacements = remainingStates.mapIndexed { idx, state ->
                    (WorkoutStateQueries.stateSetId(state) ?: state.set.id) to
                        state.copy(plateChangeResult = plateChangeResults[idx])
                }.toMap()
                replaceSetStatesAndRefreshRestReferences(machine, replacements)
            }
        } finally {
            _isPlateRecalculationInProgress.value = false
        }
    }

    /**
     * Recalculates plateChangeResult for all work sets of an exercise starting at a given state index.
     * Used after calibration RIR when the current state is Rest (so [recalculatePlatesForCurrentAndSubsequentSets] would exit early).
     * Does not change the current state index.
     */
    internal suspend fun recalculatePlatesForExerciseFromIndex(
        exerciseId: UUID,
        firstWorkSetStateIndex: Int,
        weights: List<Double>,
        equipment: Barbell
    ) {
        val machine = stateMachine ?: return
        val allStates = machine.allStates
        if (firstWorkSetStateIndex < 0 || firstWorkSetStateIndex >= allStates.size) return

        val remainingStates = WorkoutStateQueries.remainingSetStatesForExercise(
            machine = machine,
            fromIndexInclusive = firstWorkSetStateIndex,
            exerciseId = exerciseId
        )

        if (remainingStates.isEmpty() || weights.size != remainingStates.size) {
            if (weights.size != remainingStates.size) {
                Log.e(TAG, "recalculatePlatesForExerciseFromIndex: weights count (${weights.size}) doesn't match work set states count (${remainingStates.size})")
            }
            return
        }

        val initialPlates = remainingStates.first().loadedPlateConfigurationOverride
            ?: WorkoutStateQueries.previousSetStateForExercise(
                machine = machine,
                beforeIndexExclusive = firstWorkSetStateIndex,
                exerciseId = exerciseId
            )?.plateChangeResult?.currentPlates
            ?: emptyList()

        val plateChangeResults = withContext(dispatchers.default) {
            getPlateChangeResults(weights, equipment, initialPlates)
        }

        if (plateChangeResults.size != remainingStates.size) {
            Log.e(TAG, "Plate change results count (${plateChangeResults.size}) doesn't match remaining states count (${remainingStates.size})")
            return
        }

        withContext(dispatchers.main) {
            val replacements = remainingStates.mapIndexed { idx, state ->
                (WorkoutStateQueries.stateSetId(state) ?: state.set.id) to
                    state.copy(plateChangeResult = plateChangeResults[idx])
            }.toMap()
            replaceSetStatesAndRefreshRestReferences(machine, replacements)
        }
    }

    private fun replaceSetStatesAndRefreshRestReferences(
        machine: WorkoutStateMachine,
        replacements: Map<UUID, WorkoutState>,
    ) {
        val updatedMachine = WorkoutStateEditor.replaceBySetId(machine, replacements)
        WorkoutStateEditor.populateRestNextState(updatedMachine)
        stateMachine = updatedMachine
        updateStateFlowsFromMachine()
    }

    /**
     * After restoring from checkpoint, recalculates plateChangeResult for the current exercise
     * when the current state (or Rest's next state) is a weight set, so the plates page shows
     * correct plate load instead of "NOT AVAILABLE".
     */
    protected open suspend fun recalculatePlatesForCurrentExerciseAfterRecoveryIfNeeded() {
        val machine = stateMachine ?: return
        val currentState = machine.currentState
        val targetState = when (currentState) {
            is WorkoutState.Set -> currentState
            is WorkoutState.Rest -> currentState.nextState
            else -> null
        }
        val setState = targetState as? WorkoutState.Set ?: return
        if (setState.set !is WeightSet && setState.set !is BodyWeightSet) return
        val exerciseId = setState.exerciseId
        val equipment = setState.equipmentId?.let { getEquipmentById(it) } as? Barbell ?: return
        val allStates = machine.allStates
        val targetStateIndex = allStates.indexOf(setState)
        val firstWorkSetStateIndex = allStates.indexOfFirst { s ->
            s is WorkoutState.Set &&
                s.exerciseId == exerciseId &&
                (s.set is WeightSet || s.set is BodyWeightSet)
        }
        if (firstWorkSetStateIndex < 0) return
        val persistedOverrideStateIndex = allStates.indices
            .filter { index -> index <= targetStateIndex }
            .lastOrNull { index ->
                val state = allStates[index] as? WorkoutState.Set
                state?.exerciseId == exerciseId &&
                    state.loadedPlateConfigurationOverride != null
            }
        val recalculationStartIndex = persistedOverrideStateIndex ?: firstWorkSetStateIndex
        val remainingStates = WorkoutStateQueries.remainingSetStatesForExercise(
            machine = machine,
            fromIndexInclusive = recalculationStartIndex,
            exerciseId = exerciseId
        )
        if (remainingStates.isEmpty()) return
        val exercise = exercisesById[exerciseId] ?: return
        val relativeBodyWeight = if (exercise.exerciseType == ExerciseType.BODY_WEIGHT) {
            bodyWeight.value * (exercise.bodyWeightPercentage!! / 100)
        } else {
            0.0
        }
        val weights = remainingStates.map { state ->
            when (val set = state.set) {
                is WeightSet -> (state.currentSetData as? WeightSetData)?.actualWeight ?: set.weight
                is BodyWeightSet -> relativeBodyWeight + set.additionalWeight
                else -> 0.0
            }
        }
        recalculatePlatesForExerciseFromIndex(
            exerciseId = exerciseId,
            firstWorkSetStateIndex = recalculationStartIndex,
            weights = weights,
            equipment = equipment
        )
    }

    fun schedulePlateRecalculation(newWeight: Double) {
        launchDefault {
            plateRecalculationDebouncer.schedule {
                recalculatePlatesForCurrentAndSubsequentSets(newWeight)
            }
        }
    }

    suspend fun flushPlateRecalculation() {
        plateRecalculationDebouncer.flush()
    }
    
    private fun updateCurrentStateInMachine(updatedState: WorkoutState) {
        val machine = stateMachine ?: return
        stateMachine = machine.updateCurrentState(updatedState)
        updateStateFlowsFromMachine()
    }

    /**
     * Navigates to the previous logical Set state.
     *
     * Normal flow skips Rest states and calibration sets so "go back one set" returns to the last
     * completed work set. The exception is Rest immediately after a calibration set: in that case
     * the previous logical set is the calibration set itself, so we return to it instead of skipping
     * past the calibration flow.
     */
    fun goToPreviousSet() {
        stopActiveTimerForCurrentState()
        returnToPreviousSet()
        restartCurrentRestStateForManualNavigation()
    }

    private fun returnToPreviousSet() {
        val machine = stateMachine ?: return
        if (machine.isAtStart) return

        val currentState = machine.currentState
        
        // Return early if current state is Preparing or Completed
        if (currentState is WorkoutState.Preparing || currentState is WorkoutState.Completed) {
            return
        }

        // Get current set.id (works for Set, Rest, and calibration states)
        val currentSetId = WorkoutStateQueries.stateSetId(currentState) ?: return

        val previousNonRestIndex = machine.findPreviousNonRestIndex()
        val previousNonRestState = previousNonRestIndex
            ?.takeIf { it in machine.allStates.indices }
            ?.let { machine.allStates[it] }

        // Rest immediately after a calibration set should go back to that calibration set,
        // not skip over it or jump to an earlier exercise.
        val targetIndex = if (
            currentState is WorkoutState.Rest &&
            previousNonRestState is WorkoutState.Set &&
            previousNonRestState.isCalibrationSet
        ) {
            previousNonRestIndex
        } else {
            // Search backwards through allStates to find the previous Set state with different set.id
            // Start from currentIndex - 1 (the state before current) and go backwards to 0
            // Skip calibration states (CalibrationLoadSelection, CalibrationRIRSelection) and Rest states
            machine.findPreviousSetIndex(excludedSetId = currentSetId)
        } ?: return

        revisitState(machine, targetIndex)
    }

    private fun stopActiveTimerForCurrentState() {
        when (val currentState = _workoutState.value) {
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

    /** A rest reached by navigating runs from its full duration again. */
    private fun restartCurrentRestStateForManualNavigation() {
        val currentState = _workoutState.value as? WorkoutState.Rest ?: return
        val originalSetData = currentState.currentSetData as? RestSetData ?: return
        val start = originalSetData.startTimer.coerceAtLeast(0)
        val setData = originalSetData.copy(
            startTimer = start,
            endTimer = originalSetData.endTimer.coerceIn(0, start)
        )
        if (setData != originalSetData) {
            currentState.currentSetData = setData
        }
        if (setData.endTimer == setData.startTimer && currentState.startTime == null) return

        workoutTimerService.unregisterTimer(currentState.set.id)
        currentState.currentSetData = setData.copy(endTimer = setData.startTimer)
        currentState.startTime = null
    }

    fun goToNextExercise() {
        val machine = stateMachine ?: return
        val currentState = _workoutState.value as? WorkoutState.Set ?: return
        val currentExerciseId = WorkoutStateQueries.stateExerciseId(currentState) ?: return

        // Skip until we find a Set with different exerciseId or Completed state
        val newMachine = machine.skipUntil { state ->
            (state is WorkoutState.Set && WorkoutStateQueries.stateExerciseId(state) != currentExerciseId) ||
            state is WorkoutState.Completed
        }

        stateMachine = newMachine
        updateStateFlowsFromMachine()
    }

    private data class ExerciseSkipPlan(
        val exerciseId: UUID,
        val skippedSetStates: List<WorkoutState.Set>,
        val nextSetIndex: Int?
    )

    private data class FinishEarlyPlan(
        val skippedSetStates: List<WorkoutState.Set>
    )

    private fun buildExerciseSkipPlan(machine: WorkoutStateMachine): ExerciseSkipPlan? {
        val currentState = machine.currentState as? WorkoutState.Set ?: return null
        val exerciseId = currentState.exerciseId
        val skippedSetStates = machine.allStates
            .subList(machine.currentIndex, machine.allStates.size)
            .filterIsInstance<WorkoutState.Set>()
            .filter { it.exerciseId == exerciseId }
        if (skippedSetStates.isEmpty()) return null

        val nextSetIndex = WorkoutStateQueries.findNextIndex(machine) { state ->
            state is WorkoutState.Set && state.exerciseId != exerciseId
        }

        return ExerciseSkipPlan(
            exerciseId = exerciseId,
            skippedSetStates = skippedSetStates,
            nextSetIndex = nextSetIndex
        )
    }

    fun shouldCompleteAfterSkippingCurrentExercise(): Boolean {
        val machine = stateMachine ?: return false
        val plan = buildExerciseSkipPlan(machine) ?: return false
        return plan.nextSetIndex == null
    }

    private fun buildFinishEarlyPlan(machine: WorkoutStateMachine): FinishEarlyPlan {
        val skippedSetStates = machine.allStates
            .subList(machine.currentIndex, machine.allStates.size)
            .filterIsInstance<WorkoutState.Set>()
        return FinishEarlyPlan(skippedSetStates = skippedSetStates)
    }

    open fun finishWorkoutEarly(
        context: Context? = null,
        onEnd: suspend () -> Unit = {}
    ) {
        stopActiveTimerForCurrentState()
        val machineSnapshot = stateMachine ?: return
        val finishPlan = buildFinishEarlyPlan(machineSnapshot)

        launchIO {
            val skippedSetStates = finishPlan.skippedSetStates.map { setState ->
                setState.copy(
                    startTime = setState.startTime ?: LocalDateTime.now(),
                    skipped = true,
                    hasBeenExecuted = true
                ).also { copiedState ->
                    copiedState.currentSetData = copySetData(setState.currentSetData)
                }
            }

            skippedSetStates.forEach { skippedState ->
                val snapshot = workoutPersistenceCoordinator.captureSetHistorySnapshot(
                    currentState = skippedState,
                    exercisesById = exercisesById,
                    supersetIdByExerciseId = supersetIdByExerciseId,
                    exercisesBySupersetId = exercisesBySupersetId
                ) ?: return@forEach
                workoutPersistenceCoordinator.upsertSetHistorySnapshot(snapshot)
            }

            withContext(dispatchers.main) {
                val activeMachine = stateMachine ?: return@withContext
                val currentIndexSnapshot = activeMachine.currentIndex
                val updatedMachine = activeMachine.mapStatesIndexed { index, state ->
                    val setState = state as? WorkoutState.Set ?: return@mapStatesIndexed state
                    if (index < currentIndexSnapshot) {
                        return@mapStatesIndexed state
                    }

                    skippedSetStates.firstOrNull {
                        it.set.id == setState.set.id &&
                            it.setIndex == setState.setIndex &&
                            it.exerciseId == setState.exerciseId
                    } ?: setState.copy(
                        startTime = setState.startTime ?: LocalDateTime.now(),
                        skipped = true,
                        hasBeenExecuted = true
                    ).also { copiedState ->
                        copiedState.currentSetData = copySetData(setState.currentSetData)
                    }
                }
                populateNextStateForRest(updatedMachine)
                stateMachine = updatedMachine

                val workoutStart = startWorkoutTime ?: LocalDateTime.now().also {
                    startWorkoutTime = it
                }
                val completedState = WorkoutState.Completed(workoutStart).apply {
                    endWorkoutTime = LocalDateTime.now()
                }
                applyDerivedSignalTransition(_workoutState.value, completedState)
                _workoutState.value = completedState
                _nextWorkoutState.value = null
                _sessionPhase.value = WorkoutSessionPhase.COMPLETED
                _isHistoryEmpty.value = updatedMachine.isHistoryEmpty
                workoutTimerService.unregisterAll()
                rebuildScreenState()

                pushAndStoreWorkoutData(
                    isDone = true,
                    context = context,
                    endReason = WorkoutSessionEndReason.FINISHED_EARLY,
                    onEnd = onEnd
                )
            }
        }
    }

    open fun skipCurrentExercise(
        context: Context? = null,
        onEnd: suspend () -> Unit = {}
    ) {
        stopActiveTimerForCurrentState()
        val machineSnapshot = stateMachine ?: return
        val skipPlan = buildExerciseSkipPlan(machineSnapshot) ?: return

        launchIO {
            val skippedSetStates = skipPlan.skippedSetStates.map { setState ->
                setState.copy(
                    startTime = setState.startTime ?: LocalDateTime.now(),
                    skipped = true,
                    hasBeenExecuted = true
                ).also { copiedState ->
                    copiedState.currentSetData = copySetData(setState.currentSetData)
                }
            }

            skippedSetStates.forEach { skippedState ->
                val snapshot = workoutPersistenceCoordinator.captureSetHistorySnapshot(
                    currentState = skippedState,
                    exercisesById = exercisesById,
                    supersetIdByExerciseId = supersetIdByExerciseId,
                    exercisesBySupersetId = exercisesBySupersetId
                ) ?: return@forEach
                workoutPersistenceCoordinator.upsertSetHistorySnapshot(snapshot)
            }

            withContext(dispatchers.main) {
                val activeMachine = stateMachine ?: return@withContext
                val currentIndexSnapshot = activeMachine.currentIndex
                val updatedMachine = activeMachine.mapStatesIndexed { index, state ->
                    val setState = state as? WorkoutState.Set ?: return@mapStatesIndexed state
                    if (index < currentIndexSnapshot || setState.exerciseId != skipPlan.exerciseId) {
                        return@mapStatesIndexed state
                    }

                    skippedSetStates.firstOrNull {
                        it.exerciseId == setState.exerciseId &&
                            it.set.id == setState.set.id &&
                            it.setIndex == setState.setIndex
                    } ?: setState.copy(
                        startTime = setState.startTime ?: LocalDateTime.now(),
                        skipped = true,
                        hasBeenExecuted = true
                    ).also { copiedState ->
                        copiedState.currentSetData = copySetData(setState.currentSetData)
                    }
                }
                populateNextStateForRest(updatedMachine)

                if (skipPlan.nextSetIndex == null) {
                    stateMachine = updatedMachine
                    val workoutStart = startWorkoutTime ?: LocalDateTime.now().also {
                        startWorkoutTime = it
                    }
                    val completedState = WorkoutState.Completed(workoutStart).apply {
                        endWorkoutTime = LocalDateTime.now()
                    }
                    applyDerivedSignalTransition(_workoutState.value, completedState)
                    _workoutState.value = completedState
                    _nextWorkoutState.value = null
                    _sessionPhase.value = WorkoutSessionPhase.COMPLETED
                    _isHistoryEmpty.value = updatedMachine.isHistoryEmpty
                    workoutTimerService.unregisterAll()
                    rebuildScreenState()
                } else {
                    stateMachine = updatedMachine.withCurrentIndex(skipPlan.nextSetIndex)
                    updateStateFlowsFromMachine()
                    restartCurrentRestStateForManualNavigation()
                }

                pushAndStoreWorkoutData(
                    isDone = skipPlan.nextSetIndex == null,
                    context = context,
                    endReason = WorkoutSessionEndReason.COMPLETED,
                    onEnd = onEnd
                )
            }
        }
    }
}
