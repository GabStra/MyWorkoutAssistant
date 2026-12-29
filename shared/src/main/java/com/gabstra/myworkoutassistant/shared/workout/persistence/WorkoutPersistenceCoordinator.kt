package com.gabstra.myworkoutassistant.shared.workout.persistence

import com.gabstra.myworkoutassistant.shared.setdata.withVolumeContext
import com.gabstra.myworkoutassistant.shared.workout.presentation.sessionDisplayName

import android.util.Log
import com.gabstra.myworkoutassistant.shared.ExerciseInfoDao
import com.gabstra.myworkoutassistant.shared.RecurringWorkoutAuthoring
import com.gabstra.myworkoutassistant.shared.ExerciseSessionSnapshot
import com.gabstra.myworkoutassistant.shared.ExerciseSessionProgression
import com.gabstra.myworkoutassistant.shared.ExerciseSessionProgressionDao
import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.ProgressionMode
import com.gabstra.myworkoutassistant.shared.RestHistory
import com.gabstra.myworkoutassistant.shared.RestHistoryDao
import com.gabstra.myworkoutassistant.shared.RestHistoryScope
import com.gabstra.myworkoutassistant.shared.SetHistory
import com.gabstra.myworkoutassistant.shared.SetHistoryDao
import com.gabstra.myworkoutassistant.shared.Workout
import com.gabstra.myworkoutassistant.shared.CompletionRecovery
import com.gabstra.myworkoutassistant.shared.backupGson
import com.gabstra.myworkoutassistant.shared.WorkoutHistory
import com.gabstra.myworkoutassistant.shared.running.RunningResult
import com.gabstra.myworkoutassistant.shared.WorkoutRecordDao
import com.gabstra.myworkoutassistant.shared.WorkoutHistoryDao
import com.gabstra.myworkoutassistant.shared.WorkoutManager.Companion.replaceSetsInExerciseRecursively
import com.gabstra.myworkoutassistant.shared.WorkoutManager.Companion.updateWorkoutComponentsRecursively
import com.gabstra.myworkoutassistant.shared.IWorkoutStoreRepository
import com.gabstra.myworkoutassistant.shared.WorkoutStore
import com.gabstra.myworkoutassistant.shared.resolveDeloadConfig
import com.gabstra.myworkoutassistant.shared.resolveProgressionDecision
import com.gabstra.myworkoutassistant.shared.copySetData
import com.gabstra.myworkoutassistant.shared.sortedLatestFirst
import com.gabstra.myworkoutassistant.shared.workout.history.CompletedExerciseSessionMerge
import com.gabstra.myworkoutassistant.shared.workout.history.ExerciseSessionReconstruction
import com.gabstra.myworkoutassistant.shared.workoutcomponents.LoadHistoryPolicy
import com.gabstra.myworkoutassistant.shared.setdata.BodyWeightSetData
import com.gabstra.myworkoutassistant.shared.setdata.RestSetData
import com.gabstra.myworkoutassistant.shared.setdata.SetSubCategory
import com.gabstra.myworkoutassistant.shared.setdata.TimedDurationSetData
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import com.gabstra.myworkoutassistant.shared.setdata.EnduranceSetData
import com.gabstra.myworkoutassistant.shared.sets.BodyWeightSet
import com.gabstra.myworkoutassistant.shared.sets.WeightSet
import com.gabstra.myworkoutassistant.shared.stores.ExecutedRestStore
import com.gabstra.myworkoutassistant.shared.stores.ExecutedSetStore
import com.gabstra.myworkoutassistant.shared.utils.DoubleProgressionHelper
import com.gabstra.myworkoutassistant.shared.utils.ProgressionLifecycleComparisonConfig
import com.gabstra.myworkoutassistant.shared.utils.SimpleSet
import com.gabstra.myworkoutassistant.shared.utils.Ternary
import com.gabstra.myworkoutassistant.shared.utils.compareSetListsForProgressionLifecycle
import com.gabstra.myworkoutassistant.shared.utils.compareSetListsUnordered
import com.gabstra.myworkoutassistant.shared.workout.state.ProgressionState
import com.gabstra.myworkoutassistant.shared.workout.persistence.WorkoutRestHistoryOps
import com.gabstra.myworkoutassistant.shared.workout.persistence.WorkoutSetHistoryOps
import com.gabstra.myworkoutassistant.shared.workout.model.WorkoutSessionEndReason
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutState
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutStateQueries
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Superset
import com.gabstra.myworkoutassistant.shared.CompletionSyncJournal
import com.gabstra.myworkoutassistant.shared.CompletionSyncMutex
import kotlinx.coroutines.sync.withLock
import java.time.DayOfWeek
import java.time.Duration
import java.time.LocalDate
import java.time.LocalDateTime
import java.util.UUID
import java.time.temporal.TemporalAdjusters

internal class WorkoutPersistenceCoordinator(
    private val executedSetStore: ExecutedSetStore,
    private val executedRestStore: ExecutedRestStore,
    private val workoutHistoryDao: () -> WorkoutHistoryDao,
    private val setHistoryDao: () -> SetHistoryDao,
    private val restHistoryDao: () -> RestHistoryDao,
    private val exerciseInfoDao: () -> ExerciseInfoDao,
    private val exerciseSessionProgressionDao: () -> ExerciseSessionProgressionDao,
    private val workoutStoreRepository: () -> IWorkoutStoreRepository,
    private val workoutRecordDao: () -> WorkoutRecordDao,
    /** Runs the completion DB writes atomically; defaults to direct invocation for tests. */
    private val runInTransaction: suspend (suspend () -> Unit) -> Unit = { block -> block() },
    private val journalCompletionForSync: () -> Boolean = { false },
    private val tag: String = "WorkoutViewModel"
) {

    /**
     * In-process identity of a completion this coordinator already committed. A retry in the
     * same process (for example after the store file write failed) must reuse that exact row.
     * It is deliberately not derived from the stored start time: Room truncates that to whole
     * seconds, so two sessions of one workout can share it.
     */
    private var committedCompletionIdentity: CommittedCompletionIdentity? = null

    /**
     * The completion result is an incremental update to ExerciseInfo. Keep the exact pre-session
     * values while this coordinator is alive so an immediate history edit can replace that
     * session's contribution instead of incrementing counters a second time.
     */
    private data class CompletionBaseline(
        val exercise: Exercise,
        val info: com.gabstra.myworkoutassistant.shared.ExerciseInfo?,
        val plan: Pair<DoubleProgressionHelper.Plan, ProgressionState>?,
        val previous: List<SimpleSet>,
        val date: LocalDate,
        val store: WorkoutStore
    )

    private var completionBaselines = emptyMap<UUID, CompletionBaseline>()

    private data class CommittedCompletionIdentity(
        val historyId: UUID,
        val sessionStart: LocalDateTime,
        val workoutGlobalId: UUID,
    )

    data class SetHistorySnapshot(
        val setHistory: SetHistory,
        val setId: UUID,
        val order: UInt,
        val exerciseId: UUID?,
        // Round-aware upsert identity: AMRAP loops repeat (setId, order), so the
        // round disambiguates one round's row from the next.
        val supersetRound: UInt? = null,
        val isHistoryReplay: Boolean = false,
    )

    data class RestHistorySnapshot(
        val restHistory: RestHistory,
        val restSetId: UUID,
        val order: UInt,
        val exerciseId: UUID?,
    )

    data class PushWorkoutDataSnapshot(
        val startWorkoutTime: LocalDateTime,
        val selectedWorkout: Workout,
        val currentWorkoutHistory: WorkoutHistory?,
        val runningResults: List<RunningResult>,
        val endReason: WorkoutSessionEndReason,
        val heartBeatRecords: List<Int>,
        val ibiRecords: List<List<Int>> = emptyList(),
        val restRmssdMs: Double? = null,
        val restSdnnMs: Double? = null,
        val sweatLossMl: Int? = null,
        val skinTempStartC: Float? = null,
        val skinTempMaxC: Float? = null,
        val heartRateSource: String? = null,
        val heartRateStreams: Map<String, List<Int>> = emptyMap(),
        val heartRateStreamTimes: Map<String, List<Long>> = emptyMap(),
        val heartRateStreamsStartEpochMs: Long? = null,
        val cyclingPowerSamples: List<com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerHistorySample> = emptyList(),
        val executedSetsHistory: List<SetHistory>,
        val executedRestHistories: List<RestHistory>,
        val progressionByExerciseId: Map<UUID, Pair<DoubleProgressionHelper.Plan, ProgressionState>>,
        val comparisonBaselineByExerciseId: Map<UUID, List<SimpleSet>>,
        /** Stable id reused by completion retries so they upsert one session row. */
        val preferredHistoryId: UUID? = null,
        val capturedAt: LocalDateTime
    )

    fun captureSetHistorySnapshot(
        currentState: WorkoutState,
        exercisesById: Map<UUID, Exercise>,
        supersetIdByExerciseId: Map<UUID, UUID>,
        exercisesBySupersetId: Map<UUID, List<Exercise>>
    ): SetHistorySnapshot? {
        if (currentState !is WorkoutState.Set) return null
        val historyIdentity = WorkoutStateQueries.stateHistoryIdentity(currentState) ?: return null
        if (WorkoutSetHistoryOps.shouldSkipPersistingState(currentState, exercisesById)) return null

        val setData = currentState.currentSetData
        val startTime = currentState.startTime ?: LocalDateTime.now()

        if (setData is TimedDurationSetData || setData is EnduranceSetData) {
            val timerInfo = when (setData) {
                is TimedDurationSetData -> "TimedDurationSet: startTimer=${setData.startTimer}ms, endTimer=${setData.endTimer}ms, startTime=$startTime"
                is EnduranceSetData -> "EnduranceSet: startTimer=${setData.startTimer}ms, endTimer=${setData.endTimer}ms, startTime=$startTime"
            }
            Log.d(tag, "Storing timer state: $timerInfo")
        }

        val skipped = currentState.skipped
        val supersetMetadata = resolveSupersetMetadata(
            exerciseId = historyIdentity.exerciseId,
            order = historyIdentity.order,
            supersetRoundOverride = currentState.supersetRound,
            supersetIdByExerciseId = supersetIdByExerciseId,
            exercisesBySupersetId = exercisesBySupersetId
        )

        // Resolve equipment snapshot at record time so later equipment edits do not
        // change how this historical set is labeled or interpreted.
        val exercise = historyIdentity.exerciseId?.let { exercisesById[it] }
        val equipmentIdFromState = currentState.equipmentId ?: exercise?.equipmentId
        val workoutStore = workoutStoreRepository().getWorkoutStore()
        val equipmentSnapshot = equipmentIdFromState?.let { equipmentId ->
            workoutStore.equipments.find { it.id == equipmentId }
        }
        val setDataSnapshot = copySetData(setData).withVolumeContext(exercise, equipmentSnapshot?.type)

        val recordedEndTime = LocalDateTime.now()
        val persistedEndTime = resolvePersistedHistoryEndTime(
            setData = setDataSnapshot,
            startTime = startTime,
            recordedEndTime = recordedEndTime,
        )

        val newSetHistory = SetHistory(
            id = UUID.randomUUID(),
            equipmentIdSnapshot = equipmentIdFromState,
            equipmentNameSnapshot = equipmentSnapshot?.name,
            equipmentTypeSnapshot = equipmentSnapshot?.type?.name,
            setId = historyIdentity.setId,
            setData = setDataSnapshot,
            order = historyIdentity.order,
            skipped = skipped,
            exerciseId = historyIdentity.exerciseId,
            startTime = startTime,
            endTime = persistedEndTime,
            supersetId = supersetMetadata?.supersetId,
            supersetRound = supersetMetadata?.supersetRound,
            supersetExerciseIndex = supersetMetadata?.supersetExerciseIndex,
            recurringExerciseId = historyIdentity.exerciseId?.let(exercisesById::get)?.recurringExerciseId,
            exerciseDefinitionIdSnapshot = historyIdentity.exerciseId?.let(exercisesById::get)?.exerciseDefinitionId,
            exerciseTypeSnapshot = historyIdentity.exerciseId?.let(exercisesById::get)?.exerciseType?.name
        )

        return SetHistorySnapshot(
            setHistory = newSetHistory,
            isHistoryReplay = currentState.isHistoryReplay,
            setId = historyIdentity.setId,
            order = historyIdentity.order,
            exerciseId = historyIdentity.exerciseId,
            supersetRound = supersetMetadata?.supersetRound
        )
    }

    fun captureRestHistorySnapshot(
        currentState: WorkoutState,
        exercisesById: Map<UUID, Exercise>
    ): RestHistorySnapshot? {
        if (currentState !is WorkoutState.Rest) return null
        // Neither the prompt nor an optional extra countdown replaces the original rest.
        if (currentState.replay != WorkoutState.Rest.Replay.NONE) return null
        if (WorkoutRestHistoryOps.shouldSkipPersistingRest(currentState, exercisesById)) return null
        val historyIdentity = WorkoutStateQueries.stateHistoryIdentity(currentState) ?: return null
        val setDataSnapshot = copySetData(currentState.currentSetData)
        val startTime = currentState.startTime ?: LocalDateTime.now()
        val scope = if (currentState.isIntraSetRest) {
            RestHistoryScope.INTRA_EXERCISE
        } else {
            RestHistoryScope.BETWEEN_WORKOUT_COMPONENTS
        }
        val workoutComponentId =
            if (scope == RestHistoryScope.BETWEEN_WORKOUT_COMPONENTS) currentState.set.id else null
        val recordedEndTime = LocalDateTime.now()
        val persistedEndTime = resolvePersistedHistoryEndTime(
            setData = setDataSnapshot,
            startTime = startTime,
            recordedEndTime = recordedEndTime,
        )

        val newRestHistory = RestHistory(
            id = UUID.randomUUID(),
            workoutHistoryId = null,
            scope = scope,
            setData = setDataSnapshot,
            startTime = startTime,
            endTime = persistedEndTime,
            workoutComponentId = workoutComponentId,
            exerciseId = historyIdentity.exerciseId,
            restSetId = historyIdentity.setId,
            order = historyIdentity.order
        )
        return RestHistorySnapshot(
            restHistory = newRestHistory,
            restSetId = historyIdentity.setId,
            order = historyIdentity.order,
            exerciseId = historyIdentity.exerciseId
        )
    }

    private fun nextExecutionSequenceValue(): Long {
        val setMax = executedSetStore.executedSets.value.maxOfOrNull { it.executionSequence?.toLong() ?: 0L } ?: 0L
        val restMax = executedRestStore.executedRests.value.maxOfOrNull { it.executionSequence?.toLong() ?: 0L } ?: 0L
        return maxOf(setMax, restMax) + 1L
    }

    suspend fun upsertSetHistorySnapshot(snapshot: SetHistorySnapshot) {
        val key: (SetHistory) -> Boolean = { history ->
            WorkoutStateQueries.matchesSetHistory(
                history,
                snapshot.setId,
                snapshot.order,
                snapshot.exerciseId,
                snapshot.supersetRound
            )
        }
        val existing = executedSetStore.executedSets.value.firstOrNull(key)
        // Allocate on the serialized writer: several captures may be queued before any
        // of them reaches the store. A correction changes the data, not the interval.
        val timing = if (snapshot.isHistoryReplay && existing != null) existing else snapshot.setHistory
        val normalizedSnapshot = snapshot.setHistory.copy(
            executionSequence = existing?.executionSequence ?: nextExecutionSequenceValue().toUInt(),
            startTime = timing.startTime,
            endTime = timing.endTime,
        )
        executedSetStore.upsert(normalizedSnapshot, key)
    }

    suspend fun upsertRestHistorySnapshot(snapshot: RestHistorySnapshot) {
        val key: (RestHistory) -> Boolean = { history ->
            WorkoutStateQueries.matchesRestHistory(
                history,
                snapshot.restSetId,
                snapshot.order,
                snapshot.exerciseId
            )
        }
        val existing = executedRestStore.executedRests.value.firstOrNull(key)
        val normalizedSnapshot = snapshot.restHistory.copy(
            executionSequence = existing?.executionSequence ?: nextExecutionSequenceValue().toUInt(),
        )
        executedRestStore.upsert(normalizedSnapshot, key)
    }

    fun capturePushWorkoutDataSnapshot(
        startWorkoutTime: LocalDateTime?,
        selectedWorkout: Workout,
        currentWorkoutHistory: WorkoutHistory?,
        runningResults: List<RunningResult> = emptyList(),
        endReason: WorkoutSessionEndReason,
        heartBeatRecords: List<Int>,
        ibiRecords: List<List<Int>>,
        restRmssdMs: Double? = null,
        restSdnnMs: Double? = null,
        sweatLossMl: Int? = null,
        skinTempStartC: Float? = null,
        skinTempMaxC: Float? = null,
        heartRateSource: String? = null,
        heartRateStreams: Map<String, List<Int>> = emptyMap(),
        heartRateStreamTimes: Map<String, List<Long>> = emptyMap(),
        heartRateStreamsStartEpochMs: Long? = null,
        cyclingPowerSamples: List<com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerHistorySample> = emptyList(),
        progressionByExerciseId: Map<UUID, Pair<DoubleProgressionHelper.Plan, ProgressionState>>,
        preferredHistoryId: UUID? = null,
        comparisonBaselineByExerciseId: Map<UUID, List<SimpleSet>>,
        capturedAtOverride: LocalDateTime? = null,
    ): PushWorkoutDataSnapshot? {
        val startTime = startWorkoutTime ?: return null
        val executedSetsSnapshot = cloneSetHistories(executedSetStore.executedSets.value)
        val executedRestSnapshot = cloneRestHistories(executedRestStore.executedRests.value)
        return PushWorkoutDataSnapshot(
            startWorkoutTime = startTime,
            selectedWorkout = selectedWorkout,
            currentWorkoutHistory = currentWorkoutHistory,
            runningResults = runningResults,
            endReason = endReason,
            heartBeatRecords = heartBeatRecords,
            ibiRecords = ibiRecords,
            restRmssdMs = restRmssdMs,
            restSdnnMs = restSdnnMs,
            sweatLossMl = sweatLossMl,
            skinTempStartC = skinTempStartC,
            skinTempMaxC = skinTempMaxC,
            heartRateSource = heartRateSource,
            heartRateStreams = heartRateStreams,
            heartRateStreamTimes = heartRateStreamTimes,
            heartRateStreamsStartEpochMs = heartRateStreamsStartEpochMs,
            cyclingPowerSamples = cyclingPowerSamples,
            executedSetsHistory = executedSetsSnapshot,
            executedRestHistories = executedRestSnapshot,
            progressionByExerciseId = progressionByExerciseId,
            comparisonBaselineByExerciseId = comparisonBaselineByExerciseId,
            preferredHistoryId = preferredHistoryId,
            // A completed session is saved with its real completion time, so a delayed
            // retry cannot record the time spent waiting as workout duration or end time.
            // Intermediate pushes leave this null and keep capturing the current time.
            capturedAt = capturedAtOverride ?: LocalDateTime.now()
        )
    }

    suspend fun pushWorkoutData(
        snapshot: PushWorkoutDataSnapshot,
        isDone: Boolean,
        updateWorkoutStore: (WorkoutStore) -> Unit
    ): WorkoutHistory = CompletionSyncMutex.mutex.withLock {
        pushWorkoutDataLocked(snapshot, isDone, updateWorkoutStore)
    }

    /**
     * Replaces the derived contribution of an already-finalized session after its set rows are
     * edited. The caller owns the surrounding Room transaction and writes [after] separately.
     * Corrections are intentionally in-memory scoped: without the original pre-completion
     * baseline it is not safe to infer counter deltas from today's ExerciseInfo.
     */
    suspend fun applyCompletionCorrection(historyId: UUID, before: List<SetHistory>, after: List<SetHistory>) {
        check(committedCompletionIdentity?.historyId == historyId)
        val changed = after.zip(before).single { (new, old) -> new != old }.first
        // Incomplete exercises did not contribute to progression at completion.
        val baseline = completionBaselines[changed.exerciseId] ?: return
        val exercise = baseline.exercise
        val merge = ExerciseSessionReconstruction.mergeCompletedSession(
            templateSets = exercise.sets,
            rawSetHistoriesForExercise = after.filter { it.exerciseId == exercise.id },
            allRestHistories = restHistoryDao().getByWorkoutHistoryId(historyId),
            exerciseId = exercise.id,
            preservePrescription = ExerciseSessionReconstruction.shouldPreservePrescription(exercise)
        )
        persistExerciseResult(historyId, baseline, merge, correcting = true)
    }

    private suspend fun persistExerciseResult(
        historyId: UUID,
        baseline: CompletionBaseline,
        merge: com.gabstra.myworkoutassistant.shared.workout.history.CompletedExerciseSessionMerge,
        correcting: Boolean = false
    ) {
        val (exercise, exerciseInfo, progressionData, _, today, workoutStoreForComparison) = baseline
        val exerciseId = exercise.id
        val exerciseProgression = progressionData?.first
        val progressionState = progressionData?.second
        val isDeloadSession = progressionState == ProgressionState.DELOAD
        val currentSessionSnapshot = merge.snapshot
        val preparedSetHistories = merge.preparedSetHistories
        val exerciseSessionProgressionDaoRef = exerciseSessionProgressionDao()
        val priorProgression = if (correcting) {
            exerciseSessionProgressionDaoRef.getByWorkoutHistoryIdAndExerciseId(historyId, exerciseId)
        } else null
        suspend fun saveInfo(info: com.gabstra.myworkoutassistant.shared.ExerciseInfo) {
            val dao = exerciseInfoDao()
            val current = if (correcting) dao.getExerciseInfoById(exerciseId) else null
            dao.insert(if (current == null) info else info.copy(version = current.version.inc()))
        }

        var weeklyCount = 0
        if (exerciseInfo != null) {
            val lastUpdate = exerciseInfo.weeklyCompletionUpdateDate
            if (lastUpdate != null) {
                val startOfThisWeek = today.with(TemporalAdjusters.previousOrSame(DayOfWeek.MONDAY))
                val startOfLastUpdateWeek = lastUpdate.with(TemporalAdjusters.previousOrSame(DayOfWeek.MONDAY))
                if (startOfThisWeek.isEqual(startOfLastUpdateWeek)) {
                    weeklyCount = exerciseInfo.timesCompletedInAWeek
                }
            }
        }
        weeklyCount++

        val executedSets = preparedSetHistories.mapNotNull { setHistory ->
            if (isWarmupSetData(setHistory.setData)) return@mapNotNull null
            when (val setData = setHistory.setData) {
                is WeightSetData -> SimpleSet(setData.getWeight(), setData.actualReps)
                is BodyWeightSetData -> SimpleSet(setData.getWeight(), setData.actualReps)
                else -> null
            }
        }

        val expectedSets = exerciseProgression?.sets ?: emptyList()
        val vsExpected = if (exerciseProgression != null) {
            compareProgressionAwareSetLists(
                current = executedSets,
                baseline = expectedSets,
                exercise = exercise,
                workoutStore = workoutStoreForComparison,
                progressionState = progressionState
            )
        } else {
            Ternary.EQUAL
        }

        val previousSessionSets =
            baseline.previous

        val vsPrevious = if (previousSessionSets.isNotEmpty()) {
            compareProgressionAwareSetLists(
                current = executedSets,
                baseline = previousSessionSets,
                exercise = exercise,
                workoutStore = workoutStoreForComparison,
                progressionState = progressionState
            )
        } else {
            Ternary.EQUAL
        }

        val previousSessionVolume = previousSessionSets.sumOf { it.weight * it.reps }
        val expectedVolume = expectedSets.sumOf { it.weight * it.reps }
        val executedVolume = executedSets.sumOf { it.weight * it.reps }

        if (exerciseInfo == null) {
            val newExerciseInfo = com.gabstra.myworkoutassistant.shared.ExerciseInfo(
                id = exerciseId,
                bestSession = currentSessionSnapshot,
                lastSuccessfulSession = currentSessionSnapshot,
                successfulSessionCounter = if (isDeloadSession) 0u else 1u,
                sessionFailedCounter = 0u,
                completedSessionsSinceDeload = if (isDeloadSession) 0u else 1u,
                timesCompletedInAWeek = weeklyCount,
                weeklyCompletionUpdateDate = today,
                lastSessionWasDeload = isDeloadSession,
            )
            saveInfo(newExerciseInfo)
        } else {
            var updatedInfo = exerciseInfo.copy(version = exerciseInfo.version + 1u)

            if (isDeloadSession) {
                updatedInfo = updatedInfo.copy(
                    sessionFailedCounter = 0u,
                    successfulSessionCounter = 0u,
                    completedSessionsSinceDeload = 0u,
                    lastSessionWasDeload = true
                )
            } else {
                updatedInfo = updatedInfo.copy(
                    lastSessionWasDeload = false,
                    completedSessionsSinceDeload = updatedInfo.completedSessionsSinceDeload.inc()
                )

                val bestSessionSets = toExecutedWorkSets(updatedInfo.bestSession)

                if (compareProgressionAwareSetLists(
                        current = executedSets,
                        baseline = bestSessionSets,
                        exercise = exercise,
                        workoutStore = workoutStoreForComparison,
                        progressionState = progressionState
                    ) == Ternary.ABOVE
                ) {
                    updatedInfo = updatedInfo.copy(bestSession = currentSessionSnapshot)
                }

                if (progressionState != null) {
                    when (progressionState) {
                        ProgressionState.PROGRESS -> {
                            val isSuccess = exerciseProgression != null &&
                                expectedSets.isNotEmpty() &&
                                (vsExpected == Ternary.ABOVE || vsExpected == Ternary.EQUAL)
                            updatedInfo = if (isSuccess) {
                                updatedInfo.copy(
                                    lastSuccessfulSession = currentSessionSnapshot,
                                    successfulSessionCounter = updatedInfo.successfulSessionCounter.inc(),
                                    sessionFailedCounter = 0u
                                )
                            } else {
                                updatedInfo.copy(
                                    successfulSessionCounter = 0u,
                                    sessionFailedCounter = updatedInfo.sessionFailedCounter.inc()
                                )
                            }
                        }
                        ProgressionState.RETRY -> {
                            updatedInfo = when (vsExpected) {
                                Ternary.ABOVE -> updatedInfo.copy(
                                    lastSuccessfulSession = currentSessionSnapshot,
                                    successfulSessionCounter = updatedInfo.successfulSessionCounter.inc(),
                                    sessionFailedCounter = 0u
                                )
                                Ternary.EQUAL -> updatedInfo.copy(
                                    lastSuccessfulSession = currentSessionSnapshot,
                                    successfulSessionCounter = 0u,
                                    sessionFailedCounter = 0u
                                )
                                Ternary.BELOW, Ternary.MIXED -> updatedInfo
                            }
                        }
                        ProgressionState.FAILED -> {
                            updatedInfo = updatedInfo.copy(
                                successfulSessionCounter = 0u,
                                sessionFailedCounter = updatedInfo.sessionFailedCounter.inc()
                            )
                        }
                        ProgressionState.DELOAD -> Unit
                    }
                } else {
                    if (exerciseProgression != null && expectedSets.isNotEmpty()) {
                        updatedInfo = when {
                            vsExpected == Ternary.BELOW || vsExpected == Ternary.MIXED -> {
                                updatedInfo.copy(
                                    successfulSessionCounter = 0u,
                                    sessionFailedCounter = updatedInfo.sessionFailedCounter.inc()
                                )
                            }
                            vsExpected == Ternary.ABOVE || vsExpected == Ternary.EQUAL -> {
                                updatedInfo.copy(
                                    lastSuccessfulSession = currentSessionSnapshot,
                                    successfulSessionCounter = updatedInfo.successfulSessionCounter.inc(),
                                    sessionFailedCounter = 0u
                                )
                            }
                            else -> updatedInfo
                        }
                    } else {
                        val lastSessionSets = toExecutedWorkSets(updatedInfo.lastSuccessfulSession)
                        updatedInfo = when (compareProgressionAwareSetLists(
                            current = executedSets,
                            baseline = lastSessionSets,
                            exercise = exercise,
                            workoutStore = workoutStoreForComparison,
                            progressionState = progressionState
                        )) {
                            Ternary.ABOVE -> updatedInfo.copy(
                                lastSuccessfulSession = currentSessionSnapshot,
                                successfulSessionCounter = updatedInfo.successfulSessionCounter.inc(),
                                sessionFailedCounter = 0u
                            )
                            Ternary.EQUAL -> updatedInfo.copy(
                                lastSuccessfulSession = currentSessionSnapshot,
                                successfulSessionCounter = 0u,
                                sessionFailedCounter = 0u
                            )
                            Ternary.BELOW, Ternary.MIXED -> updatedInfo.copy(
                                successfulSessionCounter = 0u,
                                sessionFailedCounter = updatedInfo.sessionFailedCounter.inc()
                            )
                        }
                    }
                }
            }

            updatedInfo = updatedInfo.copy(
                timesCompletedInAWeek = weeklyCount,
                weeklyCompletionUpdateDate = today
            )
            saveInfo(updatedInfo)
        }

        if (progressionData != null && progressionState != null) {
            val progressionEntry = ExerciseSessionProgression(
                id = priorProgression?.id ?: UUID.randomUUID(),
                workoutHistoryId = historyId,
                exerciseId = exerciseId,
                expectedSets = expectedSets,
                progressionState = progressionState,
                vsExpected = vsExpected,
                vsPrevious = vsPrevious,
                previousSessionVolume = previousSessionVolume,
                expectedVolume = expectedVolume,
                executedVolume = executedVolume,
                version = priorProgression?.version?.inc() ?: 0u
            )
            exerciseSessionProgressionDaoRef.insert(progressionEntry)
        }
    }

    private suspend fun pushWorkoutDataLocked(
        snapshot: PushWorkoutDataSnapshot,
        isDone: Boolean,
        updateWorkoutStore: (WorkoutStore) -> Unit
    ): WorkoutHistory {
        val selectedWorkoutSnapshot = snapshot.selectedWorkout
        val progressionByExerciseIdSnapshot = snapshot.progressionByExerciseId
        val comparisonBaselineByExerciseIdSnapshot = snapshot.comparisonBaselineByExerciseId
        val duration = Duration.between(snapshot.startWorkoutTime, snapshot.capturedAt)
        val workoutHistoryDaoRef = workoutHistoryDao()
        val setHistoryDaoRef = setHistoryDao()
        val restHistoryDaoRef = restHistoryDao()
        val exerciseInfoDaoRef = exerciseInfoDao()
        val exerciseSessionProgressionDaoRef = exerciseSessionProgressionDao()

        // Only a history row that actually describes this workout session may be reused.
        // A stale row from another session (including one left bound after a resume) must
        // never become the base for this push, even if it was supplied as a preferred id.
        val boundHistory = snapshot.currentWorkoutHistory?.takeIf { history ->
            sameWorkoutSession(history, snapshot)
        }
        val resolvedEndReason = when {
            !isDone -> WorkoutSessionEndReason.COMPLETED
            boundHistory?.isDone == true -> boundHistory.endReason
            else -> snapshot.endReason
        }

        val proposedHistoryId = boundHistory?.id
            ?: snapshot.preferredHistoryId
            ?: UUID.randomUUID()
        val resolvedHistoryId = if (isDone) {
            val existingForProposedId = workoutHistoryDaoRef.getWorkoutHistoryById(proposedHistoryId)
            resolveCompletionHistoryId(
                proposedHistoryId = proposedHistoryId,
                existingRow = existingForProposedId,
                snapshot = snapshot,
                boundHistory = boundHistory,
            )
        } else {
            proposedHistoryId
        }

        val workoutHistoryForThisPush = if (boundHistory == null) {
            WorkoutHistory(
                id = resolvedHistoryId,
                workoutId = selectedWorkoutSnapshot.id,
                date = snapshot.capturedAt.toLocalDate(),
                duration = duration.seconds.toInt(),
                heartBeatRecords = snapshot.heartBeatRecords,
                ibiRecords = snapshot.ibiRecords,
                restRmssdMs = snapshot.restRmssdMs,
                restSdnnMs = snapshot.restSdnnMs,
                sweatLossMl = snapshot.sweatLossMl,
                skinTempStartC = snapshot.skinTempStartC,
                skinTempMaxC = snapshot.skinTempMaxC,
                heartRateSource = snapshot.heartRateSource,
                heartRateStreams = snapshot.heartRateStreams,
                heartRateStreamTimes = snapshot.heartRateStreamTimes,
                heartRateStreamsStartEpochMs = snapshot.heartRateStreamsStartEpochMs,
                cyclingPowerSamples = snapshot.cyclingPowerSamples,
                time = snapshot.capturedAt.toLocalTime(),
                startTime = snapshot.startWorkoutTime,
                isDone = isDone,
                hasBeenSentToHealth = false,
                globalId = selectedWorkoutSnapshot.globalId,
                recurringSessionId = selectedWorkoutSnapshot.recurringSessionId,
                recordedWorkoutName = selectedWorkoutSnapshot.sessionDisplayName(),
                recordedPrescriptionLabel = selectedWorkoutSnapshot.prescriptionLabel,
                recordedPrescriptionOrdinal = selectedWorkoutSnapshot.prescriptionOrdinal,
                completionSessionStart = if (isDone) snapshot.startWorkoutTime.toString() else null,
                endReason = resolvedEndReason,
                runningResults = snapshot.runningResults
            )
        } else {
            boundHistory.copy(
                id = resolvedHistoryId,
                completionSessionStart = if (isDone) snapshot.startWorkoutTime.toString() else boundHistory.completionSessionStart,
                duration = duration.seconds.toInt(),
                heartBeatRecords = snapshot.heartBeatRecords,
                ibiRecords = snapshot.ibiRecords,
                restRmssdMs = snapshot.restRmssdMs,
                restSdnnMs = snapshot.restSdnnMs,
                sweatLossMl = snapshot.sweatLossMl ?: boundHistory.sweatLossMl,
                skinTempStartC = snapshot.skinTempStartC ?: boundHistory.skinTempStartC,
                skinTempMaxC = snapshot.skinTempMaxC ?: boundHistory.skinTempMaxC,
                heartRateSource = snapshot.heartRateSource,
                heartRateStreams = snapshot.heartRateStreams,
                heartRateStreamTimes = snapshot.heartRateStreamTimes,
                heartRateStreamsStartEpochMs = snapshot.heartRateStreamsStartEpochMs,
                cyclingPowerSamples = snapshot.cyclingPowerSamples,
                time = snapshot.capturedAt.toLocalTime(),
                isDone = isDone,
                hasBeenSentToHealth = false,
                version = boundHistory.version.inc(),
                endReason = resolvedEndReason,
                runningResults = (boundHistory.runningResults + snapshot.runningResults)
                    .associateBy { it.exerciseId }
                    .values
                    .toList()
            )
        }

        if (!isDone) {
            // A late non-final save must never demote an already completed session back to an
            // in-progress row: that would orphan the done record and hide it from history.
            val alreadyDone = workoutHistoryDaoRef.getWorkoutHistoryById(workoutHistoryForThisPush.id)
            if (alreadyDone?.isDone == true) return alreadyDone
        }

        val newExecutedSetsHistory = snapshot.executedSetsHistory
            .asSequence()
            .map {
                it.copy(
                    workoutHistoryId = workoutHistoryForThisPush.id,
                    setData = copySetData(it.setData)
                )
            }
            .toList()

        val newExecutedRestHistories = snapshot.executedRestHistories.map {
            it.copy(
                workoutHistoryId = workoutHistoryForThisPush.id,
                setData = copySetData(it.setData)
            )
        }

        // An intermediate save can finish after Back or a newer queued edit. Its snapshot
        // belongs in Room, not back in the live stores. Only final review needs bound rows.
        if (isDone) {
            executedSetStore.replaceAll(newExecutedSetsHistory)
            executedRestStore.replaceAll(newExecutedRestHistories)
        }

        // A retry only runs after a conclusively failed attempt. If a previous attempt had
        // already committed this exact session and its set rows, do not run finalization
        // again: exercise counters and progression rows must stay single.
        val existingCompletionRow = if (isDone) {
            workoutHistoryDaoRef.getWorkoutHistoryById(workoutHistoryForThisPush.id)
        } else {
            null
        }
        val existingCompletionBelongsToThisSession = existingCompletionRow != null &&
            isAuthoritativeCompletionRow(
                existingRow = existingCompletionRow,
                snapshot = snapshot,
                boundHistory = boundHistory,
            )
        val existingSetRows = if (isDone) {
            setHistoryDaoRef.getSetHistoriesByWorkoutHistoryId(workoutHistoryForThisPush.id)
        } else {
            emptyList()
        }
        val completionCoreAlreadyCommitted = isDone &&
            existingCompletionBelongsToThisSession &&
            existingCompletionRow?.isDone == true &&
            // A done row without its set rows is a legacy partial write: re-run.
            (newExecutedSetsHistory.isEmpty() || existingSetRows.isNotEmpty())

        val writeHistoryAndSets: suspend () -> Unit = {
            workoutHistoryDaoRef.insertWithVersionCheck(workoutHistoryForThisPush)
            setHistoryDaoRef.replaceAllForWorkoutHistory(
                workoutHistoryForThisPush.id,
                newExecutedSetsHistory
            )
            restHistoryDaoRef.replaceAllForWorkoutHistory(
                workoutHistoryForThisPush.id,
                newExecutedRestHistories
            )
        }

        if (!isDone) {
            writeHistoryAndSets()
        } else {
            val setHistoriesByExerciseId = newExecutedSetsHistory
                .filter { it.exerciseId != null }
                .groupBy { it.exerciseId!! }

            val exercises = flattenExercises(selectedWorkoutSnapshot)

            val mergeByExerciseId = exercises
                .associate { exercise ->
                    exercise.id to ExerciseSessionReconstruction.mergeCompletedSession(
                        templateSets = exercise.sets,
                        rawSetHistoriesForExercise = setHistoriesByExerciseId[exercise.id].orEmpty(),
                        allRestHistories = newExecutedRestHistories,
                        exerciseId = exercise.id,
                        preservePrescription = ExerciseSessionReconstruction.shouldPreservePrescription(exercise),
                    )
                }

            // File-backed reads must happen outside the Room transaction: they cannot be
            // rolled back with it. Capture the store once; nothing mutates it until commit.
            val workoutStoreForComparison = workoutStoreRepository().getWorkoutStore()
            // [selectedWorkoutSnapshot] is session-hydrated (progression/history change set
            // values), so it is not a valid baseline for deciding whether the persisted definition
            // was edited. Use the definition actually stored right now; otherwise every hydrated
            // session looks like a conflicting newer edit and its completion can never persist.
            val persistedWorkoutForCompletion = workoutStoreForComparison.workouts
                .singleOrNull { it.id == selectedWorkoutSnapshot.id }

            if (completionCoreAlreadyCommitted) {
                Log.d(
                    tag,
                    "Completion ${workoutHistoryForThisPush.id} already committed; skipping duplicate finalization"
                )
            } else {
                // One DB-only transaction so a history row can never exist without its final
                // set/rest rows, and so a retry never sees partially applied progression
                // counters. No file or in-memory state is mutated inside this block.
                val baselines = mutableMapOf<UUID, CompletionBaseline>()
                runInTransaction {
                    val recovery = createCompletionRecovery(
                        historyId = workoutHistoryForThisPush.id,
                        selectedWorkoutSnapshot = selectedWorkoutSnapshot,
                        persistedWorkout = persistedWorkoutForCompletion,
                        exercises = exercises,
                        mergeByExerciseId = mergeByExerciseId,
                    )
                    workoutHistoryDaoRef.saveCompletionRecovery(recovery)
                    if (journalCompletionForSync()) {
                        workoutHistoryDaoRef.saveCompletionSyncJournal(CompletionSyncJournal(recovery.historyId, recovery.desired))
                    }
                    exerciseSessionProgressionDaoRef.deleteByWorkoutHistoryId(workoutHistoryForThisPush.id)
                    writeHistoryAndSets()
                    workoutRecordDao().deleteByWorkoutId(selectedWorkoutSnapshot.id)

                    setHistoriesByExerciseId.keys.forEach { exerciseId ->
                        val exercise = exercises.firstOrNull { it.id == exerciseId } ?: return@forEach
                        if (exercise.exerciseType != ExerciseType.WEIGHT &&
                            exercise.exerciseType != ExerciseType.BODY_WEIGHT) return@forEach
                        val merge = mergeByExerciseId.getValue(exercise.id)
                        if (!hasCompletedAllTrackableWorkSets(merge.snapshot)) return@forEach
                        val progression = progressionByExerciseIdSnapshot[exercise.id]
                        val currentInfo = exerciseInfoDaoRef.getExerciseInfoById(exercise.id)
                        // Continue the same track selected at hydration, but persist against this
                        // occurrence's own ID and sync version. Never mutate the previous week.
                        val priorId = progression?.first?.previousExerciseId?.takeIf {
                            it != exercise.id && RecurringWorkoutAuthoring.supportsNativeProgression(
                                selectedWorkoutSnapshot, exercise
                            )
                        }
                        val trackInfo = priorId?.let { exerciseInfoDaoRef.getExerciseInfoById(it) }
                            ?.copy(id = exercise.id, version = currentInfo?.version ?: 0u)
                        val baseline = CompletionBaseline(
                            exercise, trackInfo ?: currentInfo,
                            progression,
                            comparisonBaselineByExerciseIdSnapshot[exercise.id].orEmpty(),
                            LocalDate.now(), workoutStoreForComparison
                        )
                        baselines[exercise.id] = baseline
                        persistExerciseResult(workoutHistoryForThisPush.id, baseline, merge)
                    }
                } // end DB transaction
                completionBaselines = baselines

                // Remember the exact row this session committed so an in-process retry (for
                // example a failed store file write) can reuse it without trusting the
                // whole-second stored start as session identity.
                committedCompletionIdentity = CommittedCompletionIdentity(
                    historyId = workoutHistoryForThisPush.id,
                    sessionStart = snapshot.startWorkoutTime,
                    workoutGlobalId = workoutHistoryForThisPush.globalId,
                )

                // The DB completion is now durable. Apply the template merge only afterwards
                // and persist the store before publishing it in memory: a failed file write
                // must not leave the in-memory workout advanced with no durable history.
            }

            workoutHistoryDaoRef.getCompletionRecovery(workoutHistoryForThisPush.id)?.let {
                CompletionRecoveryService(workoutHistoryDaoRef, workoutStoreRepository(), setHistoryDao(), restHistoryDao()).apply(it, updateWorkoutStore)
            }
        }

        return if (completionCoreAlreadyCommitted && existingCompletionRow != null) {
            existingCompletionRow
        } else {
            workoutHistoryForThisPush
        }
    }

    /**
     * True when [history] is the row for the session being pushed.
     *
     * An in-progress row bound by the view model is authoritative for the active session.
     * Its stored start may differ from the in-memory [PushWorkoutDataSnapshot.startWorkoutTime]
     * because a resume derives the latter from completed set durations. A done row is only
     * reused when it describes this workout at the same stored start.
     */
    private fun sameWorkoutSession(
        history: WorkoutHistory,
        snapshot: PushWorkoutDataSnapshot,
    ): Boolean {
        if (history.globalId != snapshot.selectedWorkout.globalId) return false
        return !history.isDone || history.startTime == snapshot.startWorkoutTime
    }

    /**
     * True only when [existingRow] provably belongs to the session in [snapshot].
     *
     * Identity must be authoritative: the row bound to the active session, the row supplied as
     * the view model's current history, or a completion this coordinator itself committed for
     * the exact same in-memory session start. A shared workout id plus the whole-second start
     * Room stores is not identity: two sessions of the same workout can start within the same
     * second and must never absorb each other's sets.
     */
    private fun isAuthoritativeCompletionRow(
        existingRow: WorkoutHistory,
        snapshot: PushWorkoutDataSnapshot,
        boundHistory: WorkoutHistory?,
    ): Boolean {
        if (existingRow.globalId != snapshot.selectedWorkout.globalId) return false
        if (existingRow.completionSessionStart == snapshot.startWorkoutTime.toString()) return true
        if (boundHistory?.id == existingRow.id) return true
        val suppliedHistory = snapshot.currentWorkoutHistory
        if (suppliedHistory != null &&
            suppliedHistory.id == existingRow.id &&
            suppliedHistory.globalId == existingRow.globalId
        ) {
            return true
        }
        val committed = committedCompletionIdentity
        if (committed != null &&
            committed.historyId == existingRow.id &&
            committed.workoutGlobalId == existingRow.globalId &&
            committed.sessionStart == snapshot.startWorkoutTime
        ) {
            return true
        }
        // The deterministic fallback id is itself a per-session token: it encodes the exact
        // in-memory start (not the truncated stored second) together with the workout and the
        // proposed id. A done row stored under that derived id can only be this session's own
        // earlier completion, so a retry after process death stays idempotent without ever
        // adopting an unrelated row that merely shares the workout and stored second.
        val preferredId = snapshot.preferredHistoryId
        return boundHistory == null &&
            preferredId != null &&
            completionFallbackId(preferredId, snapshot) == existingRow.id
    }

    private fun completionFallbackId(
        proposedHistoryId: UUID,
        snapshot: PushWorkoutDataSnapshot,
    ): UUID {
        val sessionIdentity =
            "completion-id-fallback:$proposedHistoryId:${snapshot.selectedWorkout.globalId}:${snapshot.startWorkoutTime}"
        return UUID.nameUUIDFromBytes(sessionIdentity.toByteArray(Charsets.UTF_8))
    }

    /**
     * Returns the id the completion must be written under.
     *
     * A preferred id is only trusted when [existingRow] is provably this session's row (see
     * [isAuthoritativeCompletionRow]). Otherwise the id belongs to another session and reusing
     * it would destroy that session's history. The fallback id is derived deterministically
     * from the proposed id and session identity so every retry of this session targets the
     * same new row.
     */
    private fun resolveCompletionHistoryId(
        proposedHistoryId: UUID,
        existingRow: WorkoutHistory?,
        snapshot: PushWorkoutDataSnapshot,
        boundHistory: WorkoutHistory?,
    ): UUID {
        if (existingRow == null) return proposedHistoryId
        if (isAuthoritativeCompletionRow(existingRow, snapshot, boundHistory)) {
            return proposedHistoryId
        }
        return completionFallbackId(proposedHistoryId, snapshot)
    }

    /**
     * Applies the completed session to the workout template and persists it.
     *
     * Runs only after the DB completion transaction has committed, and writes the file
     * before publishing the store in memory. A failure therefore leaves the previous store
     * intact in memory; the committed history remains and the next retry re-applies the
     * merge without re-running progression finalization.
     */
    private fun createCompletionRecovery(
        historyId: UUID,
        selectedWorkoutSnapshot: Workout,
        persistedWorkout: Workout?,
        exercises: List<Exercise>,
        mergeByExerciseId: Map<UUID, CompletedExerciseSessionMerge>,
    ): CompletionRecovery {
        // Merge the session results into the hydrated session copy, but compare against the
        // persisted definition so recovery only reports a conflict when the stored template was
        // actually changed. A missing persisted definition keeps the previous behavior; recovery
        // will report the missing workout when it applies.
        val baselineWorkout = persistedWorkout ?: selectedWorkoutSnapshot
        // A prescribed exercise stays as stored: the session copy carries hydrated loads, which
        // the phone never sees and could not reconcile with its own template.
        val stored = flattenExercises(baselineWorkout)
            .filter(ExerciseSessionReconstruction::shouldPreservePrescription)
            .associateBy { it.id }
        val finalizedComponents = CompletedSessionWorkoutMerger.merge(
            selectedWorkoutSnapshot.workoutComponents,
            exercises,
            mergeByExerciseId,
        ).map { component ->
            when (component) {
                is Exercise -> stored[component.id] ?: component
                is Superset -> component.copy(exercises = component.exercises.map { stored[it.id] ?: it })
                else -> component
            }
        }

        val gson = backupGson()
        // When the store no longer holds the workout, [baselineWorkout] falls back to the
        // session-hydrated copy. That copy is not a persisted definition, so the row must be
        // stamped legacy; labelling it v1 would disable the evidence-based repair and leave the
        // completion permanently stuck on the hydrated baseline.
        val producerVersion = if (persistedWorkout == null) {
            CompletionRecovery.LEGACY_HYDRATED_BASELINE_VERSION
        } else {
            CompletionRecovery.CURRENT_PRODUCER_VERSION
        }
        return CompletionRecovery(
            historyId,
            gson.toJson(baselineWorkout),
            gson.toJson(baselineWorkout.copy(workoutComponents = finalizedComponents)),
            producerVersion = producerVersion,
        )
    }


    suspend fun getLastSessionFromHistory(
        exerciseId: UUID,
        workoutGlobalId: UUID,
        excludeWorkoutHistoryId: UUID?
    ): List<SetHistory> {
        val workoutHistories = workoutHistoryDao().getAllWorkoutHistories()
            .filter {
                it.globalId == workoutGlobalId &&
                    it.isDone &&
                    it.id != excludeWorkoutHistoryId
            }
            .sortedLatestFirst()

        for (workoutHistory in workoutHistories) {
            val setHistories = setHistoryDao().getSetHistoriesByWorkoutHistoryIdAndExerciseId(
                workoutHistory.id,
                exerciseId
            )

            if (setHistories.isNotEmpty()) {
                val processedSession =
                    ExerciseSessionReconstruction.prepareSetHistoriesForSnapshot(setHistories)
                if (processedSession.isNotEmpty()) {
                    return processedSession
                }
            }
        }

        return emptyList()
    }

    private fun hasCompletedAllTrackableWorkSets(snapshot: ExerciseSessionSnapshot): Boolean {
        val workSets = snapshot.sets.filter { sessionSet ->
            isTrackableWorkSet(sessionSet.set)
        }
        return workSets.isNotEmpty() && workSets.all { it.wasExecuted && !it.wasSkipped }
    }

    private fun isTrackableWorkSet(set: com.gabstra.myworkoutassistant.shared.sets.Set): Boolean = when (set) {
        is WeightSet -> set.subCategory != SetSubCategory.RestPauseSet &&
            set.subCategory != SetSubCategory.CalibrationSet &&
            set.subCategory != SetSubCategory.WarmupSet
        is BodyWeightSet -> set.subCategory != SetSubCategory.RestPauseSet &&
            set.subCategory != SetSubCategory.CalibrationSet &&
            set.subCategory != SetSubCategory.WarmupSet
        else -> false
    }

    private fun cloneSetHistories(setHistories: List<SetHistory>): List<SetHistory> {
        return setHistories.map { history -> history.copy(setData = copySetData(history.setData)) }
    }

    private fun cloneRestHistories(restHistories: List<RestHistory>): List<RestHistory> {
        return restHistories.map { history -> history.copy(setData = copySetData(history.setData)) }
    }

    private fun isWarmupSetData(setData: com.gabstra.myworkoutassistant.shared.setdata.SetData): Boolean = when (setData) {
        is WeightSetData -> setData.subCategory == SetSubCategory.WarmupSet
        is BodyWeightSetData -> setData.subCategory == SetSubCategory.WarmupSet
        else -> false
    }

    private fun isNonWorkSetData(setData: com.gabstra.myworkoutassistant.shared.setdata.SetData): Boolean = when (setData) {
        is WeightSetData -> setData.subCategory == SetSubCategory.RestPauseSet ||
            setData.subCategory == SetSubCategory.CalibrationSet ||
            setData.subCategory == SetSubCategory.WarmupSet
        is BodyWeightSetData -> setData.subCategory == SetSubCategory.RestPauseSet ||
            setData.subCategory == SetSubCategory.CalibrationSet ||
            setData.subCategory == SetSubCategory.WarmupSet
        else -> false
    }

    private fun toExecutedWorkSets(snapshot: ExerciseSessionSnapshot): List<SimpleSet> {
        return snapshot.sets.mapNotNull { setSnapshot ->
            val isNonWorkSet = when (val set = setSnapshot.set) {
                is WeightSet -> {
                    set.subCategory == SetSubCategory.RestPauseSet ||
                        set.subCategory == SetSubCategory.CalibrationSet ||
                        set.subCategory == SetSubCategory.WarmupSet
                }
                is BodyWeightSet -> {
                    set.subCategory == SetSubCategory.RestPauseSet ||
                        set.subCategory == SetSubCategory.CalibrationSet ||
                        set.subCategory == SetSubCategory.WarmupSet
                }
                else -> true
            }
            if (isNonWorkSet || !setSnapshot.wasExecuted || setSnapshot.wasSkipped) {
                return@mapNotNull null
            }
            setSnapshot.simpleSet
        }
    }

    private fun compareProgressionAwareSetLists(
        current: List<SimpleSet>,
        baseline: List<SimpleSet>,
        exercise: Exercise,
        workoutStore: WorkoutStore,
        progressionState: ProgressionState?,
    ): Ternary {
        val config = progressionLifecycleComparisonConfig(
            exercise = exercise,
            workoutStore = workoutStore,
            progressionState = progressionState,
        ) ?: return compareSetListsUnordered(current, baseline)

        return compareSetListsForProgressionLifecycle(
            current = current,
            baseline = baseline,
            config = config,
        )
    }

    private fun progressionLifecycleComparisonConfig(
        exercise: Exercise,
        workoutStore: WorkoutStore,
        progressionState: ProgressionState?,
    ): ProgressionLifecycleComparisonConfig? {
        if (progressionState == ProgressionState.RETRY || progressionState == ProgressionState.DELOAD) return null
        if (exercise.progressionMode == ProgressionMode.OFF) return null

        val availableWeights = when (exercise.exerciseType) {
            ExerciseType.WEIGHT -> {
                exercise.equipmentId
                    ?.let { equipmentId -> workoutStore.equipments.firstOrNull { it.id == equipmentId } }
                    ?.getWeightsCombinations()
                    .orEmpty()
            }
            ExerciseType.BODY_WEIGHT -> {
                val relativeBodyWeight = workoutStore.weightKg * ((exercise.bodyWeightPercentage ?: 0.0) / 100)
                val addedWeights = exercise.equipmentId
                    ?.let { equipmentId -> workoutStore.equipments.firstOrNull { it.id == equipmentId } }
                    ?.getWeightsCombinations()
                    .orEmpty()
                addedWeights.map { relativeBodyWeight + it }.toSet() + setOf(relativeBodyWeight)
            }
            else -> emptySet()
        }

        if (availableWeights.isEmpty()) return null

        return ProgressionLifecycleComparisonConfig(
            repsRange = IntRange(exercise.minReps, exercise.maxReps),
            availableWeights = availableWeights,
            jumpPolicy = DoubleProgressionHelper.LoadJumpPolicy(
                defaultPct = exercise.loadJumpDefaultPct ?: 0.025,
                maxPct = exercise.loadJumpMaxPct ?: 0.5,
                overcapUntil = exercise.loadJumpOvercapUntil ?: 2,
            ),
        )
    }

    private fun flattenExercises(workout: Workout): List<Exercise> {
        return workout.workoutComponents.filterIsInstance<Exercise>() +
            workout.workoutComponents.filterIsInstance<Superset>().flatMap { it.exercises }
    }

    private data class SupersetMetadata(
        val supersetId: UUID,
        val supersetRound: UInt,
        val supersetExerciseIndex: UInt
    )

    private fun resolveSupersetMetadata(
        exerciseId: UUID?,
        order: UInt,
        supersetRoundOverride: UInt?,
        supersetIdByExerciseId: Map<UUID, UUID>,
        exercisesBySupersetId: Map<UUID, List<Exercise>>
    ): SupersetMetadata? {
        val resolvedExerciseId = exerciseId ?: return null
        val resolvedSupersetId = supersetIdByExerciseId[resolvedExerciseId] ?: return null
        val exerciseIndex = exercisesBySupersetId[resolvedSupersetId]
            ?.indexOfFirst { it.id == resolvedExerciseId }
            ?.takeIf { it >= 0 }
            ?: return null

        return SupersetMetadata(
            supersetId = resolvedSupersetId,
            // AMRAP re-presents the same states each round; the state's live
            // supersetRound is the only round identity that advances there.
            supersetRound = supersetRoundOverride ?: order,
            supersetExerciseIndex = exerciseIndex.toUInt()
        )
    }
}
