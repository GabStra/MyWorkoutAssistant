package com.gabstra.myworkoutassistant.shared.workout.persistence

import com.gabstra.myworkoutassistant.shared.workoutcomponents.RepCountingMode
import com.gabstra.myworkoutassistant.shared.workout.assembly.WorkoutSetStateFactory
import com.gabstra.myworkoutassistant.shared.toSimpleSetOrNull
import com.gabstra.myworkoutassistant.shared.equipments.Dumbbells
import android.content.Context
import androidx.room.Room
import androidx.room.withTransaction
import androidx.test.core.app.ApplicationProvider
import com.gabstra.myworkoutassistant.shared.AppDatabase
import com.gabstra.myworkoutassistant.shared.CompletionRecovery
import com.gabstra.myworkoutassistant.shared.CompletionSyncJournal
import com.gabstra.myworkoutassistant.shared.backupGson
import com.gabstra.myworkoutassistant.shared.ExerciseInfo
import com.gabstra.myworkoutassistant.shared.ExerciseSessionSnapshot
import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.utils.DoubleProgressionHelper
import com.gabstra.myworkoutassistant.shared.utils.SimpleSet
import com.gabstra.myworkoutassistant.shared.workout.state.ProgressionState
import com.gabstra.myworkoutassistant.shared.workoutcomponents.LoadHistoryPolicy
import com.gabstra.myworkoutassistant.shared.HeartRateSource
import com.gabstra.myworkoutassistant.shared.IWorkoutStoreRepository
import com.gabstra.myworkoutassistant.shared.ProgressionMode
import com.gabstra.myworkoutassistant.shared.SetHistory
import com.gabstra.myworkoutassistant.shared.Workout
import com.gabstra.myworkoutassistant.shared.WorkoutHistory
import com.gabstra.myworkoutassistant.shared.WorkoutStore
import com.gabstra.myworkoutassistant.shared.WorkoutStoreRepository
import com.gabstra.myworkoutassistant.shared.setdata.SetSubCategory
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import com.gabstra.myworkoutassistant.shared.sets.WeightSet
import com.gabstra.myworkoutassistant.shared.stores.DefaultExecutedRestStore
import com.gabstra.myworkoutassistant.shared.stores.DefaultExecutedSetStore
import com.gabstra.myworkoutassistant.shared.workout.model.WorkoutSessionEndReason
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import java.io.File
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.LocalTime
import java.util.UUID
import kotlinx.coroutines.runBlocking
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [30])
class WorkoutPersistenceCoordinatorTest {

    private lateinit var context: Context
    private lateinit var database: AppDatabase
    private lateinit var filesDir: File
    private lateinit var workoutStoreRepository: WorkoutStoreRepository
    private lateinit var executedSetStore: DefaultExecutedSetStore
    private lateinit var coordinator: WorkoutPersistenceCoordinator

    @Before
    fun setup() {
        context = ApplicationProvider.getApplicationContext()
        database = Room.inMemoryDatabaseBuilder(context, AppDatabase::class.java)
            .allowMainThreadQueries()
            .build()
        filesDir = File(context.cacheDir, "WorkoutPersistenceCoordinatorTest-${UUID.randomUUID()}").apply {
            mkdirs()
        }
        workoutStoreRepository = WorkoutStoreRepository(filesDir)
        executedSetStore = DefaultExecutedSetStore()
        coordinator = createCoordinator()
    }

    private fun createCoordinator(
        repository: IWorkoutStoreRepository = workoutStoreRepository,
        runInTransaction: suspend (suspend () -> Unit) -> Unit = { block ->
            database.withTransaction { block() }
        },
    ) = WorkoutPersistenceCoordinator(
        executedSetStore = executedSetStore,
        executedRestStore = DefaultExecutedRestStore(),
        workoutHistoryDao = { database.workoutHistoryDao() },
        setHistoryDao = { database.setHistoryDao() },
        restHistoryDao = { database.restHistoryDao() },
        exerciseInfoDao = { database.exerciseInfoDao() },
        exerciseSessionProgressionDao = { database.exerciseSessionProgressionDao() },
        workoutStoreRepository = { repository },
        workoutRecordDao = { database.workoutRecordDao() },
        runInTransaction = runInTransaction,
        tag = "WorkoutPersistenceCoordinatorTest"
    )

    @After
    fun tearDown() {
        database.close()
        filesDir.deleteRecursively()
    }

    @Test
    fun alternatingSnapshotUsesActualEquipmentAndRetainsProgressionUnitsAfterBackup() {
        val pair = Dumbbells(UUID.randomUUID(), "Pair", emptyList())
        val workout = workout(UUID.randomUUID(), UUID.randomUUID())
        val exercise = (workout.workoutComponents.single() as Exercise).copy(
            repCountingMode = RepCountingMode.PER_SIDE, equipmentId = pair.id
        )
        workoutStoreRepository.saveWorkoutStore(WorkoutStore(
            workouts = listOf(workout.copy(workoutComponents = listOf(exercise))),
            equipments = listOf(pair), birthDateYear = 1990, weightKg = 75.0, progressionPercentageAmount = 0.0
        ))
        val state = WorkoutSetStateFactory().buildWorkoutSetState(
            exercise, exercise.sets.single(), 0, null, WeightSetData(10, 8.0, 0.0),
            historySet = null, plateChangeResult = null, exerciseInfo = null, progressionState = null,
            isWarmupSet = false, bodyWeightKg = 75.0, isUnilateral = false, isCalibrationSet = false,
            isCalibrationManagedWorkSet = false, getEquipmentById = { null }
        )
        // A recovered or edited state may have no volume context or a stale cached value.
        state.currentSetData = WeightSetData(10, 8.0, 160.0)
        val snapshot = requireNotNull(coordinator.captureSetHistorySnapshot(
            state, mapOf(exercise.id to exercise), emptyMap(), emptyMap()
        ))
        val gson = backupGson()
        val restored = gson.fromJson(gson.toJson(snapshot.setHistory), SetHistory::class.java)
        val data = restored.setData as WeightSetData
        assertEquals(20L, data.performedReps)
        assertEquals(80.0, data.volume, 0.0)
        val progression = requireNotNull(restored.toSimpleSetOrNull())
        assertEquals(10, progression.reps)
        assertEquals(8.0, progression.weight, 0.0)
    }

    @Test
    fun pushWorkoutData_doneWorkoutKeepsWarmupSetHistory() = runBlocking {
        val exerciseId = UUID.randomUUID()
        val workSetId = UUID.randomUUID()
        val workout = workout(
            exerciseId = exerciseId,
            workSetId = workSetId
        )
        workoutStoreRepository.saveWorkoutStore(
            WorkoutStore(
                workouts = listOf(workout),
                birthDateYear = 1990,
                weightKg = 75.0,
                progressionPercentageAmount = 0.0
            )
        )

        val warmupSetId = UUID.randomUUID()
        val sessionStart = LocalDateTime.of(2026, 3, 30, 10, 0, 0)
        executedSetStore.replaceAll(
            listOf(
                setHistory(
                    setId = warmupSetId,
                    exerciseId = exerciseId,
                    order = 0u,
                    sequence = 1u,
                    start = sessionStart,
                    end = sessionStart.plusMinutes(1),
                    setData = WeightSetData(
                        actualReps = 8,
                        actualWeight = 40.0,
                        volume = 320.0,
                        subCategory = SetSubCategory.WarmupSet
                    )
                ),
                setHistory(
                    setId = workSetId,
                    exerciseId = exerciseId,
                    order = 1u,
                    sequence = 2u,
                    start = sessionStart.plusMinutes(2),
                    end = sessionStart.plusMinutes(3),
                    setData = WeightSetData(
                        actualReps = 5,
                        actualWeight = 100.0,
                        volume = 500.0,
                        subCategory = SetSubCategory.WorkSet
                    )
                )
            )
        )

        val snapshot = coordinator.capturePushWorkoutDataSnapshot(
            startWorkoutTime = sessionStart,
            selectedWorkout = workout,
            currentWorkoutHistory = null,
            endReason = com.gabstra.myworkoutassistant.shared.workout.model.WorkoutSessionEndReason.COMPLETED,
            heartBeatRecords = emptyList(),
            ibiRecords = emptyList(),
            progressionByExerciseId = emptyMap(),
            comparisonBaselineByExerciseId = emptyMap()
        ) ?: error("Expected snapshot")

        val persistedWorkoutHistory = coordinator.pushWorkoutData(
            snapshot = snapshot,
            isDone = true,
            updateWorkoutStore = {}
        )

        val persistedSetHistories = database.setHistoryDao()
            .getSetHistoriesByWorkoutHistoryIdAndExerciseIdOrdered(persistedWorkoutHistory.id, exerciseId)

        assertEquals(
            listOf(warmupSetId, workSetId),
            persistedSetHistories.map { it.setId }
        )
        assertEquals(
            listOf(SetSubCategory.WarmupSet, SetSubCategory.WorkSet),
            persistedSetHistories.map { (it.setData as WeightSetData).subCategory }
        )
        assertTrue(
            executedSetStore.executedSets.value.any {
                (it.setData as? WeightSetData)?.subCategory == SetSubCategory.WarmupSet
            }
        )
    }

    @Test
    fun pushWorkoutData_repushOfFinishedEarlyWorkout_preservesExistingEndReason() = runBlocking {
        val exerciseId = UUID.randomUUID()
        val workSetId = UUID.randomUUID()
        val workout = workout(
            exerciseId = exerciseId,
            workSetId = workSetId
        )
        workoutStoreRepository.saveWorkoutStore(
            WorkoutStore(
                workouts = listOf(workout),
                birthDateYear = 1990,
                weightKg = 75.0,
                progressionPercentageAmount = 0.0
            )
        )

        val sessionStart = LocalDateTime.of(2026, 3, 30, 10, 0, 0)
        val existingHistory = WorkoutHistory(
            id = UUID.randomUUID(),
            workoutId = workout.id,
            date = sessionStart.toLocalDate(),
            time = LocalTime.of(10, 10),
            startTime = sessionStart,
            duration = 600,
            heartBeatRecords = listOf(100, 105),
            isDone = true,
            hasBeenSentToHealth = false,
            globalId = workout.globalId,
            version = 1u,
            endReason = WorkoutSessionEndReason.FINISHED_EARLY
        )

        val snapshot = coordinator.capturePushWorkoutDataSnapshot(
            startWorkoutTime = sessionStart,
            selectedWorkout = workout,
            currentWorkoutHistory = existingHistory,
            endReason = WorkoutSessionEndReason.COMPLETED,
            heartBeatRecords = listOf(100, 105, 110),
            ibiRecords = emptyList(),
            progressionByExerciseId = emptyMap(),
            comparisonBaselineByExerciseId = emptyMap()
        ) ?: error("Expected snapshot")

        val persistedWorkoutHistory = coordinator.pushWorkoutData(
            snapshot = snapshot,
            isDone = true,
            updateWorkoutStore = {}
        )

        assertEquals(WorkoutSessionEndReason.FINISHED_EARLY, persistedWorkoutHistory.endReason)
        assertEquals(
            WorkoutSessionEndReason.FINISHED_EARLY,
            database.workoutHistoryDao().getWorkoutHistoryById(persistedWorkoutHistory.id)?.endReason
        )
    }

    @Test
    fun pushWorkoutData_persistsDerivedRecoverySignals() = runBlocking {
        val workout = workout(
            exerciseId = UUID.randomUUID(),
            workSetId = UUID.randomUUID()
        )
        workoutStoreRepository.saveWorkoutStore(
            WorkoutStore(
                workouts = listOf(workout),
                birthDateYear = 1990,
                weightKg = 75.0,
                progressionPercentageAmount = 0.0
            )
        )

        val sessionStart = LocalDateTime.of(2026, 3, 30, 10, 0, 0)
        val snapshot = coordinator.capturePushWorkoutDataSnapshot(
            startWorkoutTime = sessionStart,
            selectedWorkout = workout,
            currentWorkoutHistory = null,
            endReason = WorkoutSessionEndReason.COMPLETED,
            heartBeatRecords = listOf(100, 105),
            ibiRecords = emptyList(),
            restRmssdMs = 42.5,
            restSdnnMs = 61.25,
            sweatLossMl = 780,
            progressionByExerciseId = emptyMap(),
            comparisonBaselineByExerciseId = emptyMap()
        ) ?: error("Expected snapshot")

        val persisted = coordinator.pushWorkoutData(
            snapshot = snapshot,
            isDone = true,
            updateWorkoutStore = {}
        )

        val stored = database.workoutHistoryDao().getWorkoutHistoryById(persisted.id)
            ?: error("Expected stored workout history")
        assertEquals(42.5, stored.restRmssdMs!!, 1e-9)
        assertEquals(61.25, stored.restSdnnMs!!, 1e-9)
        assertEquals(780, stored.sweatLossMl)
    }

    @Test
    fun pushWorkoutData_usesStableHistoryIdAndDoesNotDuplicateFinalizationOnRetry() = runBlocking {
        val exerciseId = UUID.randomUUID()
        val workSetId = UUID.randomUUID()
        val workout = workout(
            exerciseId = exerciseId,
            workSetId = workSetId
        )
        workoutStoreRepository.saveWorkoutStore(
            WorkoutStore(
                workouts = listOf(workout),
                birthDateYear = 1990,
                weightKg = 75.0,
                progressionPercentageAmount = 0.0
            )
        )

        val sessionStart = LocalDateTime.of(2026, 3, 30, 10, 0, 0)
        val preferredHistoryId = UUID.randomUUID()
        executedSetStore.replaceAll(
            listOf(
                setHistory(
                    setId = workSetId,
                    exerciseId = exerciseId,
                    order = 0u,
                    sequence = 1u,
                    start = sessionStart,
                    end = sessionStart.plusMinutes(2),
                    setData = WeightSetData(
                        actualReps = 5,
                        actualWeight = 100.0,
                        volume = 500.0,
                        subCategory = SetSubCategory.WorkSet
                    )
                )
            )
        )

        fun snapshot() = coordinator.capturePushWorkoutDataSnapshot(
            startWorkoutTime = sessionStart,
            selectedWorkout = workout,
            currentWorkoutHistory = null,
            endReason = WorkoutSessionEndReason.COMPLETED,
            heartBeatRecords = emptyList(),
            ibiRecords = emptyList(),
            progressionByExerciseId = emptyMap(),
            comparisonBaselineByExerciseId = emptyMap(),
            preferredHistoryId = preferredHistoryId,
        ) ?: error("Expected snapshot")

        val first = coordinator.pushWorkoutData(snapshot(), isDone = true, updateWorkoutStore = {})

        // A retry arrives with no bound history row and the same stable id, exactly like the
        // view model after a failed attempt that did not publish success.
        val second = coordinator.pushWorkoutData(snapshot(), isDone = true, updateWorkoutStore = {})

        assertEquals(preferredHistoryId, first.id)
        assertEquals(preferredHistoryId, second.id)
        assertEquals(
            "A retry must not create a second completed session",
            1,
            database.workoutHistoryDao().getAllWorkoutHistories().size
        )
        assertEquals(
            1,
            database.setHistoryDao().getSetHistoriesByWorkoutHistoryId(preferredHistoryId).size
        )
        val exerciseInfo = database.exerciseInfoDao().getExerciseInfoById(exerciseId)
        assertEquals("Exercise counters must not be incremented twice", 1u, exerciseInfo?.successfulSessionCounter)
        assertEquals(1, exerciseInfo?.timesCompletedInAWeek)
    }

    @Test
    fun pushWorkoutData_rollsBackAllDatabaseWritesWhenTransactionFailsAndRetriesOnce() = runBlocking {
        val fixture = oneSetFixture()
        val failingCoordinator = createCoordinator(
            runInTransaction = { block ->
                database.withTransaction {
                    block()
                    throw IllegalStateException("forced transaction failure")
                }
            }
        )

        var failed = false
        try {
            failingCoordinator.pushWorkoutData(
                snapshot = fixture.snapshot,
                isDone = true,
                updateWorkoutStore = {}
            )
        } catch (_: Exception) {
            failed = true
        }
        assertTrue("The transaction failure must propagate so completion can retry", failed)
        assertNull(
            "Rolled-back completion must not leave a history row",
            database.workoutHistoryDao().getWorkoutHistoryById(fixture.preferredHistoryId)
        )
        assertTrue(
            "Rolled-back completion must not leave set rows",
            database.setHistoryDao().getSetHistoriesByWorkoutHistoryId(fixture.preferredHistoryId).isEmpty()
        )
        assertNull(
            "Rolled-back completion must not increment progression counters",
            database.exerciseInfoDao().getExerciseInfoById(fixture.exerciseId)
        )

        coordinator.pushWorkoutData(fixture.snapshot, isDone = true, updateWorkoutStore = {})

        val stored = database.workoutHistoryDao().getWorkoutHistoryById(fixture.preferredHistoryId)
            ?: error("Expected stored history after retry")
        assertTrue(stored.isDone)
        assertEquals(
            1,
            database.setHistoryDao().getSetHistoriesByWorkoutHistoryId(fixture.preferredHistoryId).size
        )
        assertEquals(
            "A single retry must increment the exercise counter exactly once",
            1u,
            database.exerciseInfoDao().getExerciseInfoById(fixture.exerciseId)?.successfulSessionCounter
        )
    }

    @Test
    fun completedPushDelayedRetryPersistsProvidedCompletionTime() = runBlocking {
        val fixture = oneSetFixture()
        val completionTime = fixture.snapshot.startWorkoutTime.plusMinutes(5)

        fun completionSnapshot() = coordinator.capturePushWorkoutDataSnapshot(
            startWorkoutTime = fixture.snapshot.startWorkoutTime,
            selectedWorkout = fixture.snapshot.selectedWorkout,
            currentWorkoutHistory = null,
            endReason = WorkoutSessionEndReason.COMPLETED,
            heartBeatRecords = emptyList(),
            ibiRecords = emptyList(),
            progressionByExerciseId = emptyMap(),
            comparisonBaselineByExerciseId = emptyMap(),
            preferredHistoryId = fixture.preferredHistoryId,
            capturedAtOverride = completionTime,
        ) ?: error("Expected completion snapshot")

        val failing = createCoordinator(
            runInTransaction = { block ->
                database.withTransaction {
                    block()
                    throw IllegalStateException("forced transaction failure")
                }
            }
        )
        try {
            failing.pushWorkoutData(completionSnapshot(), isDone = true, updateWorkoutStore = {})
        } catch (_: Exception) {
        }
        assertNull(
            "The failed attempt must not leave a completion row",
            database.workoutHistoryDao().getWorkoutHistoryById(fixture.preferredHistoryId)
        )

        // The retry may happen long after the workout ended; the snapshot still describes the
        // real completion time, so waiting time must never become duration or end time.
        val retried = coordinator.pushWorkoutData(completionSnapshot(), isDone = true, updateWorkoutStore = {})
        val stored = database.workoutHistoryDao().getWorkoutHistoryById(retried.id)
            ?: error("Expected stored completion")

        assertEquals(300, stored.duration)
        assertEquals(completionTime.toLocalTime(), stored.time)
        assertEquals(completionTime.toLocalDate(), stored.date)
    }

    @Test
    fun intermediatePushWithoutCompletionTimeKeepsUsingCurrentTime() = runBlocking {
        val fixture = oneSetFixture()
        val before = LocalDateTime.now()
        val snapshot = coordinator.capturePushWorkoutDataSnapshot(
            startWorkoutTime = fixture.snapshot.startWorkoutTime,
            selectedWorkout = fixture.snapshot.selectedWorkout,
            currentWorkoutHistory = null,
            endReason = WorkoutSessionEndReason.COMPLETED,
            heartBeatRecords = emptyList(),
            ibiRecords = emptyList(),
            progressionByExerciseId = emptyMap(),
            comparisonBaselineByExerciseId = emptyMap(),
            preferredHistoryId = fixture.preferredHistoryId,
        ) ?: error("Expected intermediate snapshot")
        val after = LocalDateTime.now()

        assertFalse("Intermediate captures must not move into the past", snapshot.capturedAt.isBefore(before))
        assertFalse("Intermediate captures must stay at the current time", snapshot.capturedAt.isAfter(after))
    }
    @Test
    fun pendingCompletionRecoversAfterCoordinatorRestart() = runBlocking {
        val fixture = oneSetFixture()
        val failing = createCoordinator(repository = FailingOnceSaveRepository(workoutStoreRepository))
        try { failing.pushWorkoutData(fixture.snapshot, isDone = true, updateWorkoutStore = {}) } catch (_: Exception) { }
        assertTrue(database.workoutHistoryDao().getCompletionRecovery(fixture.preferredHistoryId) != null)
        val unresolved = CompletionRecoveryService(database.workoutHistoryDao(), workoutStoreRepository).recoverPending()
        assertTrue(unresolved.isEmpty())
        assertNull(database.workoutHistoryDao().getCompletionRecovery(fixture.preferredHistoryId))
        assertEquals(1u, database.exerciseInfoDao().getExerciseInfoById(fixture.exerciseId)?.successfulSessionCounter)
    }

    @Test
    fun completedPushBaselinesRecoveryAgainstPersistedDefinitionWhenSelectedWorkoutIsHydrated() = runBlocking {
        val fixture = oneSetFixture()
        val persistedWorkout = fixture.snapshot.selectedWorkout
        val persistedExercise = persistedWorkout.workoutComponents
            .filterIsInstance<Exercise>()
            .single()
        // Session hydration legitimately changes set values on the selected workout without
        // changing the persisted definition. Recovery must compare against the latter.
        val hydratedExercise = persistedExercise.copy(
            sets = persistedExercise.sets.map { set ->
                if (set is WeightSet) set.copy(weight = 105.0) else set
            }
        )
        val hydratedWorkout = persistedWorkout.copy(
            workoutComponents = persistedWorkout.workoutComponents.map { component ->
                if (component is Exercise) hydratedExercise else component
            }
        )
        val hydratedSetHistories = fixture.snapshot.executedSetsHistory.map { history ->
            val data = history.setData as WeightSetData
            history.copy(setData = data.copy(actualWeight = 105.0, volume = 525.0))
        }
        val snapshot = fixture.snapshot.copy(
            selectedWorkout = hydratedWorkout,
            executedSetsHistory = hydratedSetHistories,
        )

        val completed = coordinator.pushWorkoutData(
            snapshot = snapshot,
            isDone = true,
            updateWorkoutStore = {},
        )

        assertTrue(completed.isDone)
        assertNull(
            "A session-hydrated selected workout must not leave a false conflict behind",
            database.workoutHistoryDao().getCompletionRecovery(completed.id)
        )
        val storedWorkout = workoutStoreRepository.getWorkoutStore().workouts
            .single { it.id == persistedWorkout.id }
        val storedExercise = storedWorkout.workoutComponents
            .filterIsInstance<Exercise>()
            .single()
        assertEquals(105.0, (storedExercise.sets.single() as WeightSet).weight, 0.0)
    }

    @Test
    fun keepingCurrentWorkoutRetainsCompletedHistoryAndDoesNotChangeTemplate() = runBlocking {
        val fixture = oneSetFixture()
        val failing = createCoordinator(repository = FailingOnceSaveRepository(workoutStoreRepository))
        try { failing.pushWorkoutData(fixture.snapshot, isDone = true, updateWorkoutStore = {}) } catch (_: Exception) { }
        val before = workoutStoreRepository.getWorkoutStore()
        val service = CompletionRecoveryService(database.workoutHistoryDao(), workoutStoreRepository)
        service.keepCurrentWorkout(listOf(fixture.preferredHistoryId))
        assertNull(database.workoutHistoryDao().getCompletionRecovery(fixture.preferredHistoryId))
        assertTrue(database.workoutHistoryDao().getWorkoutHistoryById(fixture.preferredHistoryId)!!.isDone)
        assertEquals(1, database.setHistoryDao().getSetHistoriesByWorkoutHistoryId(fixture.preferredHistoryId).size)
        assertEquals(before.workouts, workoutStoreRepository.getWorkoutStore().workouts)
    }

    @Test
    fun pendingCompletionDoesNotOverwriteLaterWorkoutEdits() = runBlocking {
        val fixture = oneSetFixture()
        val failing = createCoordinator(repository = FailingOnceSaveRepository(workoutStoreRepository))
        try { failing.pushWorkoutData(fixture.snapshot, isDone = true, updateWorkoutStore = {}) } catch (_: Exception) { }
        val current = workoutStoreRepository.getWorkoutStore()
        val edited = current.copy(workouts = current.workouts.map { it.copy(workoutComponents = emptyList()) })
        workoutStoreRepository.saveWorkoutStore(edited)
        val unresolved = CompletionRecoveryService(
            database.workoutHistoryDao(),
            workoutStoreRepository,
            database.setHistoryDao(),
            database.restHistoryDao(),
        ).recoverPending()
        assertEquals(listOf(fixture.preferredHistoryId), unresolved)
        assertEquals(edited.workouts, workoutStoreRepository.getWorkoutStore().workouts)
        assertTrue(database.workoutHistoryDao().getCompletionRecovery(fixture.preferredHistoryId) != null)
    }

    @Test
    fun legacyHydratedCompletionRecoveryIsReconciledFromPersistedSessionEvidence() = runBlocking {
        val fixture = oneSetFixture(actualWeight = 105.0)
        val failing = createCoordinator(repository = FailingOnceSaveRepository(workoutStoreRepository))
        try { failing.pushWorkoutData(fixture.snapshot, isDone = true, updateWorkoutStore = {}) } catch (_: Exception) { }
        writeLegacyHydratedRecovery(fixture.preferredHistoryId, hydratedBaselineWeight = 110.0)
        assertEquals(100.0, storedWorkSetWeight(fixture), 0.0)

        // Controlled replay of the pre-fix comparison: the hydrated baseline is not the stored
        // definition, so the recovery reports a false conflict and the template stays unchanged.
        val legacyUnresolved = CompletionRecoveryService(database.workoutHistoryDao(), workoutStoreRepository).recoverPending()
        assertEquals(listOf(fixture.preferredHistoryId), legacyUnresolved)
        assertEquals(100.0, storedWorkSetWeight(fixture), 0.0)

        val reconciled = CompletionRecoveryService(
            database.workoutHistoryDao(),
            workoutStoreRepository,
            database.setHistoryDao(),
            database.restHistoryDao(),
        )
        assertTrue(reconciled.recoverPending(allowLegacyApply = true).isEmpty())
        assertNull(database.workoutHistoryDao().getCompletionRecovery(fixture.preferredHistoryId))
        assertEquals(105.0, storedWorkSetWeight(fixture), 0.0)
        assertEquals(
            "Reconciliation must never duplicate the completed session",
            1,
            database.workoutHistoryDao().getAllWorkoutHistories().size
        )
        assertEquals(
            "Reconciliation must never duplicate session set rows",
            1,
            database.setHistoryDao().getSetHistoriesByWorkoutHistoryId(fixture.preferredHistoryId).size
        )
    }

    @Test
    fun legacyHydratedCompletionRecoveryKeepsConflictWhenWorkoutWasStructurallyEdited() = runBlocking {
        val fixture = oneSetFixture(actualWeight = 105.0)
        val failing = createCoordinator(repository = FailingOnceSaveRepository(workoutStoreRepository))
        try { failing.pushWorkoutData(fixture.snapshot, isDone = true, updateWorkoutStore = {}) } catch (_: Exception) { }
        writeLegacyHydratedRecovery(fixture.preferredHistoryId, hydratedBaselineWeight = 110.0)

        // A genuine post-completion edit that removes the session's exercises must not be
        // overwritten by legacy reconciliation.
        val current = workoutStoreRepository.getWorkoutStore()
        val edited = current.copy(workouts = current.workouts.map { it.copy(workoutComponents = emptyList()) })
        workoutStoreRepository.saveWorkoutStore(edited)

        val unresolved = CompletionRecoveryService(
            database.workoutHistoryDao(),
            workoutStoreRepository,
            database.setHistoryDao(),
            database.restHistoryDao(),
        ).recoverPending(allowLegacyApply = true)

        assertEquals(listOf(fixture.preferredHistoryId), unresolved)
        assertEquals(edited.workouts, workoutStoreRepository.getWorkoutStore().workouts)
        assertTrue(database.workoutHistoryDao().getCompletionRecovery(fixture.preferredHistoryId) != null)
    }

    @Test
    fun legacyValueOnlyPerformedSetEditIsNotOverwrittenAutomatically() = runBlocking {
        val fixture = oneSetFixture(actualWeight = 105.0)
        val failing = createCoordinator(repository = FailingOnceSaveRepository(workoutStoreRepository))
        try { failing.pushWorkoutData(fixture.snapshot, isDone = true, updateWorkoutStore = {}) } catch (_: Exception) { }
        writeLegacyHydratedRecovery(fixture.preferredHistoryId, hydratedBaselineWeight = 110.0)

        // The user edits the performed set's value after finishing (same set id, new value).
        editStoredWorkSetWeight(fixture, 103.0)

        val service = CompletionRecoveryService(
            database.workoutHistoryDao(),
            workoutStoreRepository,
            database.setHistoryDao(),
            database.restHistoryDao(),
        )

        // Automatic recovery must not guess: the value stays, the row stays pending.
        assertEquals(listOf(fixture.preferredHistoryId), service.recoverPending())
        assertEquals(103.0, storedWorkSetWeight(fixture), 0.0)
        assertTrue(service.hasAmbiguousLegacyPending())
        assertTrue(database.workoutHistoryDao().getCompletionRecovery(fixture.preferredHistoryId) != null)

        // Only an explicit user choice applies the recorded result.
        assertTrue(service.recoverPending(allowLegacyApply = true).isEmpty())
        assertEquals(105.0, storedWorkSetWeight(fixture), 0.0)
        assertNull(database.workoutHistoryDao().getCompletionRecovery(fixture.preferredHistoryId))
        assertEquals(
            "Explicit apply must never duplicate the completed session",
            1,
            database.workoutHistoryDao().getAllWorkoutHistories().size
        )
        assertEquals(
            "Explicit apply must never duplicate session set rows",
            1,
            database.setHistoryDao().getSetHistoriesByWorkoutHistoryId(fixture.preferredHistoryId).size
        )
    }

    @Test
    fun legacyRecoveryPreservesSyncJournalUntilExplicitApply() = runBlocking {
        val fixture = oneSetFixture(actualWeight = 105.0)
        val failing = createCoordinator(repository = FailingOnceSaveRepository(workoutStoreRepository))
        try { failing.pushWorkoutData(fixture.snapshot, isDone = true, updateWorkoutStore = {}) } catch (_: Exception) { }
        writeLegacyHydratedRecovery(fixture.preferredHistoryId, hydratedBaselineWeight = 110.0)
        val stored = database.workoutHistoryDao().getCompletionRecovery(fixture.preferredHistoryId)
            ?: error("Expected a pending recovery row")
        database.workoutHistoryDao().saveCompletionSyncJournal(
            CompletionSyncJournal(fixture.preferredHistoryId, stored.desired)
        )

        val service = CompletionRecoveryService(
            database.workoutHistoryDao(),
            workoutStoreRepository,
            database.setHistoryDao(),
            database.restHistoryDao(),
        )

        assertEquals(listOf(fixture.preferredHistoryId), service.recoverPending())
        assertEquals(
            "Automatic recovery must not drop an unsynced completion",
            1,
            database.workoutHistoryDao().getCompletionSyncJournal()
                .count { it.historyId == fixture.preferredHistoryId }
        )

        assertTrue(service.recoverPending(allowLegacyApply = true).isEmpty())
        assertEquals(
            "An explicit apply keeps the completion queued for the phone",
            1,
            database.workoutHistoryDao().getCompletionSyncJournal()
                .count { it.historyId == fixture.preferredHistoryId }
        )
    }

    @Test
    fun completionWithoutPersistedBaselineIsStampedLegacyAndRepairsFromEvidence() = runBlocking {
        val fixture = oneSetFixture(actualWeight = 105.0)
        val original = workoutStoreRepository.getWorkoutStore()
        // No persisted definition: the producer must fall back to the hydrated snapshot but label
        // the row legacy, otherwise the v1 path can never repair it.
        workoutStoreRepository.saveWorkoutStore(original.copy(workouts = emptyList()))

        try { coordinator.pushWorkoutData(fixture.snapshot, isDone = true, updateWorkoutStore = {}) } catch (_: Exception) { }

        val recovery = database.workoutHistoryDao().getCompletionRecovery(fixture.preferredHistoryId)
            ?: error("Expected a pending recovery row")
        assertEquals(
            "A hydrated fallback baseline must not be labelled as a persisted v1 baseline",
            CompletionRecovery.LEGACY_HYDRATED_BASELINE_VERSION,
            recovery.producerVersion
        )

        // The workout reappears; automatic recovery still refuses to guess, explicit apply repairs.
        workoutStoreRepository.saveWorkoutStore(original)
        val service = CompletionRecoveryService(
            database.workoutHistoryDao(),
            workoutStoreRepository,
            database.setHistoryDao(),
            database.restHistoryDao(),
        )
        assertEquals(listOf(fixture.preferredHistoryId), service.recoverPending())
        assertEquals(100.0, storedWorkSetWeight(fixture), 0.0)
        assertTrue(service.recoverPending(allowLegacyApply = true).isEmpty())
        assertEquals(105.0, storedWorkSetWeight(fixture), 0.0)
        assertNull(database.workoutHistoryDao().getCompletionRecovery(fixture.preferredHistoryId))
    }

    @Test
    fun weeklyCompletionContinuesCountersUnderCurrentExerciseId() = runBlocking {
        val fixture = oneSetFixture()
        val previous = ExerciseInfo(
            id = UUID.randomUUID(), bestSession = ExerciseSessionSnapshot(),
            lastSuccessfulSession = ExerciseSessionSnapshot(), successfulSessionCounter = 2u,
            sessionFailedCounter = 0u, lastSessionWasDeload = false,
            completedSessionsSinceDeload = 3u, version = 8u,
        )
        val dao = database.exerciseInfoDao()
        dao.insert(previous)
        val template = fixture.snapshot.selectedWorkout
        val exercise = (template.workoutComponents.single() as Exercise).copy(
            progressionMode = ProgressionMode.DOUBLE_PROGRESSION,
            recurringExerciseId = UUID.randomUUID(), loadHistoryPolicy = LoadHistoryPolicy.LAST_WORKING_LOAD,
        )
        val weekly = template.copy(
            workoutComponents = listOf(exercise), recurringSessionId = UUID.randomUUID(),
            prescriptionOrdinal = 2, nativeWeeklyProgression = true,
        )
        workoutStoreRepository.saveWorkoutStore(workoutStoreRepository.getWorkoutStore().copy(workouts = listOf(weekly)))
        val plan = DoubleProgressionHelper.Plan(listOf(SimpleSet(100.0, 5)), 500.0, 490.0, previous.id)
        val snapshot = fixture.snapshot.copy(
            selectedWorkout = weekly,
            progressionByExerciseId = mapOf(exercise.id to (plan to ProgressionState.PROGRESS)),
        )
        coordinator.pushWorkoutData(snapshot, isDone = true, updateWorkoutStore = {})
        val info = requireNotNull(dao.getExerciseInfoById(exercise.id))
        assertEquals(4u, info.completedSessionsSinceDeload)
        assertEquals(3u, info.successfulSessionCounter)
        assertEquals(1u, info.version)
        assertEquals(previous, dao.getExerciseInfoById(previous.id))
    }

    @Test
    fun normalCompletionStillAppliesWithoutLeavingARecoveryRow() = runBlocking {
        val fixture = oneSetFixture(actualWeight = 105.0)
        val completed = coordinator.pushWorkoutData(fixture.snapshot, isDone = true, updateWorkoutStore = {})
        assertTrue(completed.isDone)
        assertNull(
            "A clean completion must not leave a recovery row behind",
            database.workoutHistoryDao().getCompletionRecovery(completed.id)
        )
        assertEquals(105.0, storedWorkSetWeight(fixture), 0.0)
    }

    @Test
    fun pushWorkoutData_storeWriteFailureAfterCommitRetriesWithoutDuplicatingProgression() = runBlocking {
        val fixture = oneSetFixture()
        val failingRepository = FailingOnceSaveRepository(workoutStoreRepository)
        val flakyCoordinator = createCoordinator(repository = failingRepository)
        var publishedWorkoutStore: WorkoutStore? = null

        var failed = false
        try {
            flakyCoordinator.pushWorkoutData(
                snapshot = fixture.snapshot,
                isDone = true,
                updateWorkoutStore = { publishedWorkoutStore = it }
            )
        } catch (_: Exception) {
            failed = true
        }
        assertTrue("A store save failure must propagate so completion can retry", failed)
        assertNull(
            "The in-memory store must not be published before the file write succeeds",
            publishedWorkoutStore
        )

        val committed = database.workoutHistoryDao().getWorkoutHistoryById(fixture.preferredHistoryId)
            ?: error("The DB completion must stay committed even when the store write fails")
        assertTrue("A committed completion must not be lost to a store failure", committed.isDone)
        assertTrue("The committed row must retain the pending store update", database.workoutHistoryDao().getCompletionRecovery(committed.id) != null)
        assertEquals(fixture.snapshot.startWorkoutTime.toString(), committed.completionSessionStart)
        assertEquals(
            1,
            database.setHistoryDao().getSetHistoriesByWorkoutHistoryId(fixture.preferredHistoryId).size
        )
        assertEquals(
            "The first attempt must increment progression exactly once",
            1u,
            database.exerciseInfoDao().getExerciseInfoById(fixture.exerciseId)?.successfulSessionCounter
        )

        val retried = coordinator.pushWorkoutData(
            snapshot = fixture.snapshot,
            isDone = true,
            updateWorkoutStore = {}
        )

        assertEquals(fixture.preferredHistoryId, retried.id)
        assertTrue(
            "The pending marker is cleared only after the store save succeeds",
            database.workoutHistoryDao().getCompletionRecovery(fixture.preferredHistoryId) == null
        )
        assertEquals(
            "A retry after a store failure must not create a second session",
            1,
            database.workoutHistoryDao().getAllWorkoutHistories().size
        )
        assertEquals(
            "A retry after a store failure must not increment progression again",
            1u,
            database.exerciseInfoDao().getExerciseInfoById(fixture.exerciseId)?.successfulSessionCounter
        )
        assertEquals(
            1,
            database.setHistoryDao().getSetHistoriesByWorkoutHistoryId(fixture.preferredHistoryId).size
        )
    }

    @Test
    fun pushWorkoutData_stalePreferredHistoryIdFromAnotherSessionIsNotOverwritten() = runBlocking {
        val exerciseId = UUID.randomUUID()
        val workSetId = UUID.randomUUID()
        val workout = workout(exerciseId = exerciseId, workSetId = workSetId)
        val otherWorkout = workout(exerciseId = UUID.randomUUID(), workSetId = UUID.randomUUID())
        workoutStoreRepository.saveWorkoutStore(
            WorkoutStore(
                workouts = listOf(workout),
                birthDateYear = 1990,
                weightKg = 75.0,
                progressionPercentageAmount = 0.0
            )
        )

        val staleHistoryId = UUID.randomUUID()
        val staleStart = LocalDateTime.of(2026, 3, 30, 9, 0, 0)
        database.workoutHistoryDao().insert(
            workoutHistory(staleHistoryId, otherWorkout, staleStart)
        )

        val sessionStart = LocalDateTime.of(2026, 3, 30, 10, 0, 0)
        executedSetStore.replaceAll(
            listOf(
                setHistory(
                    setId = workSetId,
                    exerciseId = exerciseId,
                    order = 0u,
                    sequence = 1u,
                    start = sessionStart,
                    end = sessionStart.plusMinutes(2),
                    setData = WeightSetData(
                        actualReps = 5,
                        actualWeight = 100.0,
                        volume = 500.0,
                        subCategory = SetSubCategory.WorkSet
                    )
                )
            )
        )
        val snapshot = coordinator.capturePushWorkoutDataSnapshot(
            startWorkoutTime = sessionStart,
            selectedWorkout = workout,
            currentWorkoutHistory = null,
            endReason = WorkoutSessionEndReason.COMPLETED,
            heartBeatRecords = emptyList(),
            ibiRecords = emptyList(),
            progressionByExerciseId = emptyMap(),
            comparisonBaselineByExerciseId = emptyMap(),
            preferredHistoryId = staleHistoryId,
        ) ?: error("Expected snapshot")

        val persisted = coordinator.pushWorkoutData(snapshot, isDone = true, updateWorkoutStore = {})

        assertNotEquals(
            "A stale id from another session must never receive this session's completion",
            staleHistoryId,
            persisted.id
        )
        assertEquals(workout.id, persisted.workoutId)
        assertEquals(workout.globalId, persisted.globalId)
        val untouched = database.workoutHistoryDao().getWorkoutHistoryById(staleHistoryId)
            ?: error("The other session's history must be preserved")
        assertEquals(otherWorkout.id, untouched.workoutId)
        assertTrue(untouched.isDone)
        assertEquals(
            "Both sessions must exist as separate rows",
            2,
            database.workoutHistoryDao().getAllWorkoutHistories().size
        )
        assertEquals(
            1,
            database.setHistoryDao().getSetHistoriesByWorkoutHistoryId(persisted.id).size
        )
        assertTrue(
            "Set rows must not be attached to the other session",
            database.setHistoryDao().getSetHistoriesByWorkoutHistoryId(staleHistoryId).isEmpty()
        )

        val retried = coordinator.pushWorkoutData(snapshot, isDone = true, updateWorkoutStore = {})
        assertEquals("A retry must keep the same fallback id", persisted.id, retried.id)
        assertEquals(2, database.workoutHistoryDao().getAllWorkoutHistories().size)
        assertEquals(1, database.setHistoryDao().getSetHistoriesByWorkoutHistoryId(persisted.id).size)
    }

    @Test
    fun pushWorkoutData_resumedSessionReusesBoundInProgressRowDespiteDerivedStart() = runBlocking {
        val exerciseId = UUID.randomUUID()
        val workSetId = UUID.randomUUID()
        val workout = workout(exerciseId = exerciseId, workSetId = workSetId)
        workoutStoreRepository.saveWorkoutStore(
            WorkoutStore(
                workouts = listOf(workout),
                birthDateYear = 1990,
                weightKg = 75.0,
                progressionPercentageAmount = 0.0
            )
        )

        val storedStart = LocalDateTime.of(2026, 3, 30, 10, 0, 0)
        val derivedStart = storedStart.plusMinutes(7)
        val boundHistory = workoutHistory(UUID.randomUUID(), workout, storedStart).copy(
            isDone = false,
            version = 2u,
        )
        database.workoutHistoryDao().insert(boundHistory)

        executedSetStore.replaceAll(
            listOf(
                setHistory(
                    setId = workSetId,
                    exerciseId = exerciseId,
                    order = 0u,
                    sequence = 1u,
                    start = derivedStart,
                    end = derivedStart.plusMinutes(2),
                    setData = WeightSetData(
                        actualReps = 5,
                        actualWeight = 100.0,
                        volume = 500.0,
                        subCategory = SetSubCategory.WorkSet
                    )
                )
            )
        )
        val snapshot = coordinator.capturePushWorkoutDataSnapshot(
            startWorkoutTime = derivedStart,
            selectedWorkout = workout,
            currentWorkoutHistory = boundHistory,
            endReason = WorkoutSessionEndReason.COMPLETED,
            heartBeatRecords = emptyList(),
            ibiRecords = emptyList(),
            progressionByExerciseId = emptyMap(),
            comparisonBaselineByExerciseId = emptyMap(),
            preferredHistoryId = boundHistory.id,
        ) ?: error("Expected snapshot")

        val persisted = coordinator.pushWorkoutData(snapshot, isDone = true, updateWorkoutStore = {})

        assertEquals(
            "A resumed session must finalize its bound row, not mint a second session",
            boundHistory.id,
            persisted.id
        )
        assertEquals(1, database.workoutHistoryDao().getAllWorkoutHistories().size)
        assertTrue(database.workoutHistoryDao().getWorkoutHistoryById(boundHistory.id)!!.isDone)
        assertEquals(
            1,
            database.setHistoryDao().getSetHistoriesByWorkoutHistoryId(boundHistory.id).size
        )
    }

    @Test
    fun pushWorkoutData_sameWorkoutSameSecondStalePreferredIdIsNotReused() = runBlocking {
        val exerciseId = UUID.randomUUID()
        val workSetId = UUID.randomUUID()
        val workout = workout(exerciseId = exerciseId, workSetId = workSetId)
        workoutStoreRepository.saveWorkoutStore(
            WorkoutStore(
                workouts = listOf(workout),
                birthDateYear = 1990,
                weightKg = 75.0,
                progressionPercentageAmount = 0.0
            )
        )

        // Session A finished at 10:00:00.000; Room keeps only the whole second.
        val previousSessionStart = LocalDateTime.of(2026, 3, 30, 10, 0, 0)
        val staleHistoryId = UUID.randomUUID()
        database.workoutHistoryDao().insert(
            workoutHistory(staleHistoryId, workout, previousSessionStart).copy(version = 3u)
        )

        // Session B is the same workout and starts inside the same stored second.
        val sessionStart = LocalDateTime.of(2026, 3, 30, 10, 0, 0, 900_000_000)
        executedSetStore.replaceAll(
            listOf(
                setHistory(
                    setId = workSetId,
                    exerciseId = exerciseId,
                    order = 0u,
                    sequence = 1u,
                    start = sessionStart,
                    end = sessionStart.plusMinutes(2),
                    setData = WeightSetData(
                        actualReps = 5,
                        actualWeight = 100.0,
                        volume = 500.0,
                        subCategory = SetSubCategory.WorkSet
                    )
                )
            )
        )
        val snapshot = coordinator.capturePushWorkoutDataSnapshot(
            startWorkoutTime = sessionStart,
            selectedWorkout = workout,
            currentWorkoutHistory = null,
            endReason = WorkoutSessionEndReason.COMPLETED,
            heartBeatRecords = emptyList(),
            ibiRecords = emptyList(),
            progressionByExerciseId = emptyMap(),
            comparisonBaselineByExerciseId = emptyMap(),
            preferredHistoryId = staleHistoryId,
        ) ?: error("Expected snapshot")

        val persisted = coordinator.pushWorkoutData(snapshot, isDone = true, updateWorkoutStore = {})

        assertNotEquals(
            "A done row that merely shares the workout and stored second is not this session",
            staleHistoryId,
            persisted.id
        )
        assertEquals(workout.id, persisted.workoutId)
        assertEquals(workout.globalId, persisted.globalId)
        val untouched = database.workoutHistoryDao().getWorkoutHistoryById(staleHistoryId)
            ?: error("The earlier session must be preserved")
        assertTrue(untouched.isDone)
        assertEquals(
            "The earlier session's row must not be rewritten",
            3,
            untouched.version.toInt()
        )
        assertTrue(
            "The earlier session must not receive this session's sets",
            database.setHistoryDao().getSetHistoriesByWorkoutHistoryId(staleHistoryId).isEmpty()
        )
        assertEquals(
            "Both sessions must exist as separate completed rows",
            2,
            database.workoutHistoryDao().getAllWorkoutHistories().size
        )
        assertEquals(
            1,
            database.setHistoryDao().getSetHistoriesByWorkoutHistoryId(persisted.id).size
        )

        val retried = coordinator.pushWorkoutData(snapshot, isDone = true, updateWorkoutStore = {})
        assertEquals("A retry must keep this session's own id", persisted.id, retried.id)
        assertEquals(2, database.workoutHistoryDao().getAllWorkoutHistories().size)
    }

    @Test
    fun pushWorkoutData_lateNonFinalDoesNotReopenDoneHistory() = runBlocking {
        val fixture = oneSetFixture()
        val done = coordinator.pushWorkoutData(
            snapshot = fixture.snapshot,
            isDone = true,
            updateWorkoutStore = {}
        )
        assertTrue(database.workoutHistoryDao().getWorkoutHistoryById(done.id)!!.isDone)

        val lateSnapshot = coordinator.capturePushWorkoutDataSnapshot(
            startWorkoutTime = fixture.snapshot.startWorkoutTime,
            selectedWorkout = fixture.snapshot.selectedWorkout,
            currentWorkoutHistory = done,
            endReason = WorkoutSessionEndReason.COMPLETED,
            heartBeatRecords = emptyList(),
            ibiRecords = emptyList(),
            progressionByExerciseId = emptyMap(),
            comparisonBaselineByExerciseId = emptyMap(),
            preferredHistoryId = done.id,
        ) ?: error("Expected late snapshot")

        val returned = coordinator.pushWorkoutData(
            snapshot = lateSnapshot,
            isDone = false,
            updateWorkoutStore = {}
        )

        assertEquals("A late save must return the completed row", done.id, returned.id)
        val stored = database.workoutHistoryDao().getWorkoutHistoryById(done.id)
            ?: error("The completed row must survive")
        assertTrue("A late non-final save must never reopen a done row", stored.isDone)
        assertEquals(
            "A late non-final save must not create another session",
            1,
            database.workoutHistoryDao().getAllWorkoutHistories().size
        )
        assertEquals(
            1,
            database.setHistoryDao().getSetHistoriesByWorkoutHistoryId(done.id).size
        )
    }

    /**
     * Rewrites the just-written recovery row into the pre-v1881 shape: the baseline is the
     * session-hydrated copy, while the desired definition still carries the real session result.
     */
    private suspend fun writeLegacyHydratedRecovery(historyId: UUID, hydratedBaselineWeight: Double) {
        val stored = database.workoutHistoryDao().getCompletionRecovery(historyId)
            ?: error("Expected a pending recovery row")
        val gson = backupGson()
        val desiredWorkout = gson.fromJson(stored.desired, Workout::class.java)
        val hydratedBaseline = desiredWorkout.copy(
            workoutComponents = desiredWorkout.workoutComponents.map { component ->
                if (component is Exercise) {
                    component.copy(
                        sets = component.sets.map { set ->
                            if (set is WeightSet) set.copy(weight = hydratedBaselineWeight) else set
                        }
                    )
                } else {
                    component
                }
            }
        )
        database.workoutHistoryDao().saveCompletionRecovery(
            CompletionRecovery(
                historyId = historyId,
                baseline = gson.toJson(hydratedBaseline),
                desired = stored.desired,
                producerVersion = CompletionRecovery.LEGACY_HYDRATED_BASELINE_VERSION,
            )
        )
    }

    private fun storedWorkSetWeight(fixture: OneSetFixture): Double =
        workoutStoreRepository.getWorkoutStore().workouts
            .single { it.id == fixture.snapshot.selectedWorkout.id }
            .workoutComponents
            .filterIsInstance<Exercise>()
            .single()
            .sets
            .filterIsInstance<WeightSet>()
            .single()
            .weight

    /** Simulates a post-completion value-only edit of the performed set in the stored workout. */
    private fun editStoredWorkSetWeight(fixture: OneSetFixture, newWeight: Double) {
        val current = workoutStoreRepository.getWorkoutStore()
        val edited = current.copy(
            workouts = current.workouts.map { workout ->
                if (workout.id != fixture.snapshot.selectedWorkout.id) {
                    workout
                } else {
                    workout.copy(
                        workoutComponents = workout.workoutComponents.map { component ->
                            when (component) {
                                is Exercise -> component.copy(
                                    sets = component.sets.map { set ->
                                        if (set is WeightSet) set.copy(weight = newWeight) else set
                                    }
                                )
                                else -> component
                            }
                        }
                    )
                }
            }
        )
        workoutStoreRepository.saveWorkoutStore(edited)
    }
    private data class OneSetFixture(
        val exerciseId: UUID,
        val preferredHistoryId: UUID,
        val snapshot: WorkoutPersistenceCoordinator.PushWorkoutDataSnapshot,
    )

    private suspend fun oneSetFixture(actualWeight: Double = 100.0): OneSetFixture {
        val exerciseId = UUID.randomUUID()
        val workSetId = UUID.randomUUID()
        val workout = workout(exerciseId = exerciseId, workSetId = workSetId)
        workoutStoreRepository.saveWorkoutStore(
            WorkoutStore(
                workouts = listOf(workout),
                birthDateYear = 1990,
                weightKg = 75.0,
                progressionPercentageAmount = 0.0
            )
        )

        val sessionStart = LocalDateTime.of(2026, 3, 30, 10, 0, 0)
        val preferredHistoryId = UUID.randomUUID()
        executedSetStore.replaceAll(
            listOf(
                setHistory(
                    setId = workSetId,
                    exerciseId = exerciseId,
                    order = 0u,
                    sequence = 1u,
                    start = sessionStart,
                    end = sessionStart.plusMinutes(2),
                    setData = WeightSetData(
                        actualReps = 5,
                        actualWeight = actualWeight,
                        volume = actualWeight * 5,
                        subCategory = SetSubCategory.WorkSet
                    )
                )
            )
        )
        val snapshot = coordinator.capturePushWorkoutDataSnapshot(
            startWorkoutTime = sessionStart,
            selectedWorkout = workout,
            currentWorkoutHistory = null,
            endReason = WorkoutSessionEndReason.COMPLETED,
            heartBeatRecords = emptyList(),
            ibiRecords = emptyList(),
            progressionByExerciseId = emptyMap(),
            comparisonBaselineByExerciseId = emptyMap(),
            preferredHistoryId = preferredHistoryId,
        ) ?: error("Expected snapshot")
        return OneSetFixture(exerciseId, preferredHistoryId, snapshot)
    }

    private class FailingOnceSaveRepository(
        private val delegate: IWorkoutStoreRepository,
    ) : IWorkoutStoreRepository {
        private var shouldFail = true

        override fun getWorkoutStore(): WorkoutStore = delegate.getWorkoutStore()

        override fun saveWorkoutStore(workoutStore: WorkoutStore) {
            if (shouldFail) {
                shouldFail = false
                throw IllegalStateException("forced store save failure")
            }
            delegate.saveWorkoutStore(workoutStore)
        }

        override fun saveWorkoutStoreFromJson(workoutStoreJson: String) {
            delegate.saveWorkoutStoreFromJson(workoutStoreJson)
        }
    }

    private fun workoutHistory(
        id: UUID,
        workout: Workout,
        start: LocalDateTime,
    ) = WorkoutHistory(
        id = id,
        workoutId = workout.id,
        date = start.toLocalDate(),
        time = start.toLocalTime(),
        startTime = start,
        duration = 60,
        heartBeatRecords = emptyList(),
        ibiRecords = emptyList(),
        isDone = true,
        hasBeenSentToHealth = false,
        globalId = workout.globalId,
    )

    private fun workout(
        exerciseId: UUID,
        workSetId: UUID
    ): Workout {
        val exercise = Exercise(
            id = exerciseId,
            enabled = true,
            name = "Bench Press",
            notes = "",
            sets = listOf(WeightSet(workSetId, 5, 100.0)),
            exerciseType = ExerciseType.WEIGHT,
            minReps = 5,
            maxReps = 10,
            lowerBoundMaxHRPercent = null,
            upperBoundMaxHRPercent = null,
            equipmentId = null,
            bodyWeightPercentage = null,
            generateWarmUpSets = true,
            progressionMode = ProgressionMode.OFF,
            keepScreenOn = false,
            showCountDownTimer = false,
            intraSetRestInSeconds = null,
            loadJumpDefaultPct = null,
            loadJumpMaxPct = null,
            loadJumpOvercapUntil = null
        )
        return Workout(
            id = UUID.randomUUID(),
            name = "Warmup History Test",
            description = "",
            workoutComponents = listOf(exercise),
            order = 0,
            enabled = true,
            heartRateSource = HeartRateSource.WATCH_SENSOR,
            creationDate = LocalDate.of(2026, 3, 30),
            previousVersionId = null,
            nextVersionId = null,
            isActive = true,
            timesCompletedInAWeek = null,
            globalId = UUID.randomUUID(),
            type = 0
        )
    }

    private fun setHistory(
        setId: UUID,
        exerciseId: UUID,
        order: UInt,
        sequence: UInt,
        start: LocalDateTime,
        end: LocalDateTime,
        setData: WeightSetData
    ): SetHistory {
        return SetHistory(
            id = UUID.randomUUID(),
            workoutHistoryId = null,
            exerciseId = exerciseId,
            setId = setId,
            order = order,
            startTime = start,
            endTime = end,
            setData = setData,
            skipped = false,
            executionSequence = sequence
        )
    }
}
