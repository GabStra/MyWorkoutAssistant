package com.gabstra.myworkoutassistant.shared.workout.progression

import android.content.Context
import androidx.room.Room
import androidx.test.core.app.ApplicationProvider
import com.gabstra.myworkoutassistant.shared.AppDatabase
import com.gabstra.myworkoutassistant.shared.DeloadConfig
import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.ExerciseInfo
import com.gabstra.myworkoutassistant.shared.ProgressionMode
import com.gabstra.myworkoutassistant.shared.Workout
import com.gabstra.myworkoutassistant.shared.WorkoutStore
import com.gabstra.myworkoutassistant.shared.ExerciseSessionSnapshot
import com.gabstra.myworkoutassistant.shared.SessionSetSnapshot
import com.gabstra.myworkoutassistant.shared.SetHistory
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import com.gabstra.myworkoutassistant.shared.setdata.SetSubCategory
import com.gabstra.myworkoutassistant.shared.equipments.BaseWeight
import com.gabstra.myworkoutassistant.shared.equipments.Dumbbell
import com.gabstra.myworkoutassistant.shared.buildExerciseSessionSnapshot
import com.gabstra.myworkoutassistant.shared.exerciseSessionSnapshotFromSets
import com.gabstra.myworkoutassistant.shared.toSets
import com.gabstra.myworkoutassistant.shared.sets.BodyWeightSet
import com.gabstra.myworkoutassistant.shared.sets.RestSet
import com.gabstra.myworkoutassistant.shared.sets.WeightSet
import com.gabstra.myworkoutassistant.shared.utils.DoubleProgressionHelper
import com.gabstra.myworkoutassistant.shared.utils.SimpleSet
import com.gabstra.myworkoutassistant.shared.workout.state.ProgressionState
import com.gabstra.myworkoutassistant.shared.workout.session.withHistoryPolicyLoads
import com.gabstra.myworkoutassistant.shared.WorkoutManager
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.workoutcomponents.LoadHistoryPolicy
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Superset
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import java.time.DayOfWeek
import java.time.LocalDate
import java.time.temporal.TemporalAdjusters
import java.util.UUID

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [30])
class WorkoutProgressionServiceTest {

    private lateinit var database: AppDatabase
    private lateinit var context: Context

    @Before
    fun setup() {
        context = ApplicationProvider.getApplicationContext()
        database = Room.inMemoryDatabaseBuilder(context, AppDatabase::class.java)
            .allowMainThreadQueries()
            .build()
    }

    @After
    fun tearDown() {
        database.close()
    }

    @Test
    fun weeklyLoadUsesPriorPerformanceAndKeepsCurrentPrescription() = kotlinx.coroutines.runBlocking {
        val first = WeightSet(UUID.randomUUID(), 6, 0.0, shouldReapplyHistoryToSet = false, note = "Pause")
        val rest = RestSet(UUID.randomUUID(), 75)
        val second = WeightSet(UUID.randomUUID(), 8, 0.0, shouldReapplyHistoryToSet = false)
        val exercise = testExercise().copy(
            sets = listOf(first, rest, second),
            loadHistoryPolicy = LoadHistoryPolicy.LAST_WORKING_LOAD,
            recurringExerciseId = UUID.randomUUID(),
            requiresLoadCalibration = true,
        )
        val prior = SetHistory(
            id = UUID.randomUUID(), exerciseId = UUID.randomUUID(), setId = UUID.randomUUID(),
            order = 0u, startTime = null, endTime = null, skipped = false,
            setData = WeightSetData(12, 80.0, 960.0), recurringExerciseId = exercise.recurringExerciseId,
        )
        val mapped = mapOf(first.id to prior, second.id to prior)
        assertTrue(exercise.withHistoryPolicyLoads(mapped).requiresLoadCalibration)
        assertTrue(exercise.withHistoryPolicyLoads(mapped - second.id, true).requiresLoadCalibration)
        val ready = exercise.withHistoryPolicyLoads(mapped, true)
        assertFalse(ready.requiresLoadCalibration)
        val workout = Workout(
            id = UUID.randomUUID(), name = "Week 2", description = "",
            workoutComponents = listOf(ready), order = 0, creationDate = LocalDate.now(),
            globalId = UUID.randomUUID(), type = 0, recurringSessionId = UUID.randomUUID(),
            prescriptionOrdinal = 2, nativeWeeklyProgression = true,
        )
        val service = testService()
        suspend fun generate(rows: List<SetHistory>, template: Workout = workout) = service.generateProgressions(
            selectedWorkout = template, bodyWeightKg = 80.0, getEquipmentById = { null },
            getWeightByEquipment = { setOf(70.0, 80.0, 82.0) }, weightsByEquipment = mutableMapOf(),
            latestSetHistoriesByExerciseId = mapOf(exercise.id to rows),
        ).progressionByExerciseId[exercise.id]

        assertEquals(null, generate(emptyList()))
        val (plan, state) = requireNotNull(generate(listOf(prior)))
        assertEquals(ProgressionState.PROGRESS, state)
        assertEquals(prior.exerciseId, plan.previousExerciseId)
        assertEquals(960.0, plan.previousVolume, 0.0)
        assertEquals(82.0 * 14, plan.newVolume, 0.0)
        val built = service.buildExerciseWithProgression(ready, plan, 80.0, nativeWeeklyProgression = true)
        assertEquals(
            listOf(first.copy(weight = 82.0, shouldReapplyHistoryToSet = false), rest,
                second.copy(weight = 82.0, shouldReapplyHistoryToSet = false)),
            built.sets,
        )
        val short = prior.copy(setData = WeightSetData(8, 80.0, 640.0))
        val ranged = ready.copy(sets = listOf(first.copy(shouldReapplyHistoryToSet = true), rest, second))
        val stepped = requireNotNull(generate(listOf(short), workout.copy(workoutComponents = listOf(ranged)))).first.sets
        assertEquals(80.0, stepped.first().weight, 0.0)
        assertTrue(stepped.first().reps in 9..12)
        assertEquals(8, stepped.last().reps)

        database.exerciseInfoDao().insert(ExerciseInfo(
            id = requireNotNull(prior.exerciseId), bestSession = ExerciseSessionSnapshot(),
            lastSuccessfulSession = ExerciseSessionSnapshot(), successfulSessionCounter = 0u,
            sessionFailedCounter = 2u, lastSessionWasDeload = false, completedSessionsSinceDeload = 1u,
        ))
        val (deload, decision) = requireNotNull(generate(listOf(prior)))
        assertEquals(ProgressionState.DELOAD, decision)
        assertEquals(listOf(SimpleSet(70.0, 6), SimpleSet(70.0, 8)), deload.sets)
    }

    @Test
    fun generateProgressions_bodyWeightWithEquipmentStartingAtBw_selectsHeavierAvailableLoad() {
        val equipment = Dumbbell(
            id = UUID.randomUUID(),
            name = "Test Dumbbell",
            availableDumbbells = listOf(
                BaseWeight(5.0),
                BaseWeight(10.0)
            )
        )
        val exercise = Exercise(
            id = UUID.randomUUID(),
            enabled = true,
            name = "Pull-up",
            notes = "",
            sets = listOf(
                BodyWeightSet(
                    id = UUID.randomUUID(),
                    reps = 12,
                    additionalWeight = 0.0
                )
            ),
            exerciseType = ExerciseType.BODY_WEIGHT,
            minReps = 8,
            maxReps = 12,
            lowerBoundMaxHRPercent = null,
            upperBoundMaxHRPercent = null,
            equipmentId = equipment.id,
            bodyWeightPercentage = 100.0,
            progressionMode = ProgressionMode.DOUBLE_PROGRESSION,
            loadJumpDefaultPct = 0.025,
            loadJumpMaxPct = 0.5,
            loadJumpOvercapUntil = 2
        )
        val workout = Workout(
            id = UUID.randomUUID(),
            name = "Workout",
            description = "",
            workoutComponents = listOf(exercise),
            order = 0,
            creationDate = LocalDate.now(),
            globalId = UUID.randomUUID(),
            type = 0
        )
        val service = WorkoutProgressionService(
            exerciseInfoDao = { database.exerciseInfoDao() },
            setHistoryDao = { database.setHistoryDao() },
            workoutHistoryDao = { database.workoutHistoryDao() },
            exerciseSessionProgressionDao = { database.exerciseSessionProgressionDao() },
            workoutStoreProvider = {
                WorkoutStore(
                    workouts = emptyList(),
                    equipments = listOf(equipment),
                    accessoryEquipments = emptyList(),
                    workoutPlans = emptyList(),
                    birthDateYear = 1990,
                    weightKg = 80.0,
                    progressionPercentageAmount = 0.1
                )
            }
        )

        val result = kotlinx.coroutines.runBlocking {
            service.generateProgressions(
                selectedWorkout = workout,
                bodyWeightKg = 80.0,
                getEquipmentById = { id -> if (id == equipment.id) equipment else null },
                getWeightByEquipment = { loadedEquipment -> loadedEquipment?.getWeightsCombinations() ?: emptySet() },
                weightsByEquipment = mutableMapOf()
            )
        }

        val (plan, _) = result.progressionByExerciseId.getValue(exercise.id)
        assertTrue(
            "Next session should select a total load heavier than bodyweight when BW-only set hits the top of the rep range",
            plan.sets.all { it.weight > 80.0 }
        )

        val progressedExercise = service.buildExerciseWithProgression(
            exercise = exercise,
            plan = plan,
            bodyWeightKg = 80.0
        )
        val progressedSet = progressedExercise.sets.single() as BodyWeightSet

        assertEquals(
            "Progression should convert the heavier total load back into a positive additional weight",
            5.0,
            progressedSet.additionalWeight,
            0.0001
        )
    }

    @Test
    fun prescribedWeightIgnoresProgressionAndLastSuccessfulTargets() = kotlinx.coroutines.runBlocking {
        val target = WeightSet(UUID.randomUUID(), reps = 9, weight = 32.5)
        val exercise = testExercise(equipmentId = null).copy(
            sets = listOf(target),
            loadHistoryPolicy = LoadHistoryPolicy.PRESCRIBED_WEIGHT,
            progressionMode = ProgressionMode.DOUBLE_PROGRESSION,
            requiresLoadCalibration = false,
        )
        val higherHistory = SetHistory(
            id = UUID.randomUUID(), setId = target.id, order = 0u,
            startTime = null, endTime = null,
            setData = WeightSetData(actualReps = 12, actualWeight = 60.0, volume = 720.0),
            skipped = false,
        )
        val previousTarget = WeightSet(target.id, reps = 12, weight = 60.0)
        val service = testService()
        val preprocessed = service.buildPreProcessedSets(
            exercise,
            mapOf((exercise.id to target.id) to higherHistory),
            SessionDecision(
                progressionState = ProgressionState.DELOAD,
                shouldLoadLastSuccessfulSession = true,
                lastSuccessfulSession = ExerciseSessionSnapshot(
                    sets = listOf(SessionSetSnapshot(target.id, previousTarget)),
                ),
            ),
        )
        val progressed = service.buildExerciseWithProgression(
            exercise,
            DoubleProgressionHelper.Plan(
                sets = listOf(SimpleSet(weight = 60.0, reps = 12)),
                newVolume = 720.0,
                previousVolume = 0.0,
            ),
            bodyWeightKg = 80.0,
        )
        val generated = service.generateProgressions(
            selectedWorkout = Workout(
                id = UUID.randomUUID(), name = "Fixed", description = "",
                workoutComponents = listOf(exercise), order = 0, creationDate = LocalDate.now(),
                globalId = UUID.randomUUID(), type = 0,
            ),
            bodyWeightKg = 80.0,
            getEquipmentById = { null },
            getWeightByEquipment = { emptySet() },
            weightsByEquipment = mutableMapOf(),
        )

        assertEquals(listOf(target), preprocessed)
        assertEquals(listOf(target), progressed.sets)
        assertTrue(generated.progressionByExerciseId.isEmpty())
    }

    @Test
    fun buildPreProcessedSets_preservesRestSets_whenLoadingLastSuccessfulSession() {
        val w1 = UUID.randomUUID()
        val w2 = UUID.randomUUID()
        val restId = UUID.randomUUID()
        val exercise = Exercise(
            id = UUID.randomUUID(),
            enabled = true,
            name = "Squat",
            notes = "",
            sets = listOf(
                WeightSet(w1, 10, 50.0),
                RestSet(restId, 90),
                WeightSet(w2, 8, 50.0)
            ),
            exerciseType = ExerciseType.WEIGHT,
            minReps = 6,
            maxReps = 12,
            lowerBoundMaxHRPercent = null,
            upperBoundMaxHRPercent = null,
            equipmentId = UUID.randomUUID(),
            bodyWeightPercentage = null,
            progressionMode = ProgressionMode.DOUBLE_PROGRESSION,
            loadJumpDefaultPct = 0.025,
            loadJumpMaxPct = 0.5,
            loadJumpOvercapUntil = 2
        )
        val service = WorkoutProgressionService(
            exerciseInfoDao = { database.exerciseInfoDao() },
            setHistoryDao = { database.setHistoryDao() },
            workoutHistoryDao = { database.workoutHistoryDao() },
            exerciseSessionProgressionDao = { database.exerciseSessionProgressionDao() },
            workoutStoreProvider = { testWorkoutStore() }
        )
        val snapshotOnlyWorkSets = exerciseSessionSnapshotFromSets(
            listOf(
                WeightSet(w1, 10, 52.5),
                WeightSet(w2, 8, 52.5)
            )
        )
        val sessionDecision = SessionDecision(
            progressionState = ProgressionState.RETRY,
            shouldLoadLastSuccessfulSession = true,
            lastSuccessfulSession = snapshotOnlyWorkSets
        )
        val result = service.buildPreProcessedSets(exercise, emptyMap(), sessionDecision)
        assertEquals(3, result.size)
        assertTrue(result[1] is RestSet)
        assertEquals(90, (result[1] as RestSet).timeInSeconds)
        assertEquals(52.5, (result[0] as WeightSet).weight, 0.001)
        assertEquals(52.5, (result[2] as WeightSet).weight, 0.001)
    }

    @Test
    fun buildExerciseWithProgression_preservesRestBetweenWorkSets_matchingTemplateOrder() {
        val w1 = UUID.randomUUID()
        val w2 = UUID.randomUUID()
        val w3 = UUID.randomUUID()
        val r1 = UUID.randomUUID()
        val r2 = UUID.randomUUID()
        val exercise = Exercise(
            id = UUID.randomUUID(),
            enabled = true,
            name = "Ramp",
            notes = "",
            sets = listOf(
                WeightSet(w1, 8, 40.0),
                RestSet(r1, 60),
                WeightSet(w2, 10, 40.0),
                RestSet(r2, 60),
                WeightSet(w3, 12, 40.0)
            ),
            exerciseType = ExerciseType.WEIGHT,
            minReps = 6,
            maxReps = 15,
            lowerBoundMaxHRPercent = null,
            upperBoundMaxHRPercent = null,
            equipmentId = UUID.randomUUID(),
            bodyWeightPercentage = null,
            progressionMode = ProgressionMode.DOUBLE_PROGRESSION,
            loadJumpDefaultPct = 0.025,
            loadJumpMaxPct = 0.5,
            loadJumpOvercapUntil = 2
        )
        val service = WorkoutProgressionService(
            exerciseInfoDao = { database.exerciseInfoDao() },
            setHistoryDao = { database.setHistoryDao() },
            workoutHistoryDao = { database.workoutHistoryDao() },
            exerciseSessionProgressionDao = { database.exerciseSessionProgressionDao() },
            workoutStoreProvider = { testWorkoutStore() }
        )
        val plan = DoubleProgressionHelper.Plan(
            sets = listOf(
                SimpleSet(42.0, 8),
                SimpleSet(42.0, 10),
                SimpleSet(42.0, 12)
            ),
            newVolume = 1.0,
            previousVolume = 1.0
        )
        val progressed = service.buildExerciseWithProgression(exercise, plan, bodyWeightKg = 80.0)
        assertEquals(5, progressed.sets.size)
        assertEquals(w1, (progressed.sets[0] as WeightSet).id)
        assertTrue(progressed.sets[1] is RestSet)
        assertEquals(r1, (progressed.sets[1] as RestSet).id)
        assertEquals(w2, (progressed.sets[2] as WeightSet).id)
        assertTrue(progressed.sets[3] is RestSet)
        assertEquals(r2, (progressed.sets[3] as RestSet).id)
        assertEquals(w3, (progressed.sets[4] as WeightSet).id)
    }

    @Test
    fun buildExerciseSessionSnapshot_roundTrip_preservesRestSetCount() {
        val w1 = UUID.randomUUID()
        val w2 = UUID.randomUUID()
        val restId = UUID.randomUUID()
        val sets = listOf(
            WeightSet(w1, 10, 50.0),
            RestSet(restId, 90),
            WeightSet(w2, 8, 50.0)
        )
        val snapshot = buildExerciseSessionSnapshot(sets, emptyList())
        val roundTrip = snapshot.toSets()
        assertEquals(3, roundTrip.size)
        assertTrue(roundTrip[1] is RestSet)
        assertEquals(90, (roundTrip[1] as RestSet).timeInSeconds)
    }

    @Test
    fun buildExerciseWithProgression_marksProgressedWorkSetsToKeepProgrammedTargets() {
        val setId = UUID.randomUUID()
        val exercise = Exercise(
            id = UUID.randomUUID(),
            enabled = true,
            name = "Bench",
            notes = "",
            sets = listOf(WeightSet(setId, 8, 80.0)),
            exerciseType = ExerciseType.WEIGHT,
            minReps = 6,
            maxReps = 12,
            lowerBoundMaxHRPercent = null,
            upperBoundMaxHRPercent = null,
            equipmentId = UUID.randomUUID(),
            bodyWeightPercentage = null,
            progressionMode = ProgressionMode.DOUBLE_PROGRESSION,
            loadJumpDefaultPct = null,
            loadJumpMaxPct = null,
            loadJumpOvercapUntil = null
        )
        val service = WorkoutProgressionService(
            exerciseInfoDao = { database.exerciseInfoDao() },
            setHistoryDao = { database.setHistoryDao() },
            workoutHistoryDao = { database.workoutHistoryDao() },
            exerciseSessionProgressionDao = { database.exerciseSessionProgressionDao() },
            workoutStoreProvider = { testWorkoutStore() }
        )
        val plan = DoubleProgressionHelper.Plan(
            sets = listOf(SimpleSet(82.5, 9)),
            newVolume = 742.5,
            previousVolume = 640.0
        )

        val progressed = service.buildExerciseWithProgression(exercise, plan, bodyWeightKg = 80.0)
        val progressedSet = progressed.sets.single() as WeightSet

        assertFalse(progressedSet.shouldReapplyHistoryToSet)
    }

    @Test
    fun completion_replaceSetsFromSessionSnapshot_preservesRestSets_whenExerciseTemplateHasRests() {
        val w1 = UUID.randomUUID()
        val w2 = UUID.randomUUID()
        val restId = UUID.randomUUID()
        val exercise = Exercise(
            id = UUID.randomUUID(),
            enabled = true,
            name = "Bench",
            notes = "",
            sets = listOf(
                WeightSet(w1, 10, 60.0),
                RestSet(restId, 90),
                WeightSet(w2, 8, 60.0)
            ),
            exerciseType = ExerciseType.WEIGHT,
            minReps = 6,
            maxReps = 12,
            lowerBoundMaxHRPercent = null,
            upperBoundMaxHRPercent = null,
            equipmentId = UUID.randomUUID(),
            bodyWeightPercentage = null,
            progressionMode = ProgressionMode.OFF,
            loadJumpDefaultPct = null,
            loadJumpMaxPct = null,
            loadJumpOvercapUntil = null
        )
        val workout = Workout(
            id = UUID.randomUUID(),
            name = "W",
            description = "",
            workoutComponents = listOf(exercise),
            order = 0,
            creationDate = LocalDate.now(),
            globalId = UUID.randomUUID(),
            type = 0
        )
        val newSets = buildExerciseSessionSnapshot(exercise.sets, emptyList()).toSets()
        assertEquals(3, newSets.size)
        assertTrue(newSets[1] is RestSet)
        assertEquals(90, (newSets[1] as RestSet).timeInSeconds)
        val updated = WorkoutManager.replaceSetsInExerciseRecursively(
            workout.workoutComponents,
            exercise,
            newSets
        )
        val updatedExercise = updated.filterIsInstance<Exercise>().single()
        assertEquals(3, updatedExercise.sets.size)
        assertNotNull(updatedExercise.sets[1] as? RestSet)
        assertEquals(90, (updatedExercise.sets[1] as RestSet).timeInSeconds)
    }

    @Test
    fun computeSessionDecision_sameWeekRepeatWithoutFailures_stillProgresses() {
        val exerciseId = UUID.randomUUID()
        val today = LocalDate.now()
        val sameWeekDate = today.with(TemporalAdjusters.previousOrSame(DayOfWeek.MONDAY))
        kotlinx.coroutines.runBlocking {
            database.exerciseInfoDao().insert(
                ExerciseInfo(
                    id = exerciseId,
                    bestSession = exerciseSessionSnapshotFromSets(emptyList()),
                    lastSuccessfulSession = exerciseSessionSnapshotFromSets(emptyList()),
                    successfulSessionCounter = 2u,
                    sessionFailedCounter = 0u,
                    lastSessionWasDeload = false,
                    timesCompletedInAWeek = 2,
                    weeklyCompletionUpdateDate = sameWeekDate
                )
            )
        }
        val service = WorkoutProgressionService(
            exerciseInfoDao = { database.exerciseInfoDao() },
            setHistoryDao = { database.setHistoryDao() },
            workoutHistoryDao = { database.workoutHistoryDao() },
            exerciseSessionProgressionDao = { database.exerciseSessionProgressionDao() },
            workoutStoreProvider = { testWorkoutStore() }
        )

        val decision = kotlinx.coroutines.runBlocking {
            service.computeSessionDecision(
                exercise = Exercise(
                    id = exerciseId,
                    enabled = true,
                    name = "Bench",
                    notes = "",
                    sets = listOf(WeightSet(UUID.randomUUID(), 8, 80.0)),
                    exerciseType = ExerciseType.WEIGHT,
                    minReps = 6,
                    maxReps = 12,
                    lowerBoundMaxHRPercent = null,
                    upperBoundMaxHRPercent = null,
                    equipmentId = UUID.randomUUID(),
                    bodyWeightPercentage = null,
                    progressionMode = ProgressionMode.DOUBLE_PROGRESSION
                )
            )
        }

        assertEquals(ProgressionState.PROGRESS, decision.progressionState)
        assertEquals(false, decision.shouldLoadLastSuccessfulSession)
    }

    @Test
    fun computeSessionDecision_failThresholdHit_producesDeload() {
        val exerciseId = UUID.randomUUID()
        val exercise = testExercise(
            id = exerciseId,
            deloadFailedSessionsThreshold = 2
        )
        kotlinx.coroutines.runBlocking {
            database.exerciseInfoDao().insert(
                ExerciseInfo(
                    id = exerciseId,
                    bestSession = exerciseSessionSnapshotFromSets(emptyList()),
                    lastSuccessfulSession = exerciseSessionSnapshotFromSets(
                        listOf(WeightSet(UUID.randomUUID(), 10, 80.0))
                    ),
                    successfulSessionCounter = 0u,
                    sessionFailedCounter = 2u,
                    lastSessionWasDeload = false,
                    completedSessionsSinceDeload = 1u
                )
            )
        }
        val service = testService(
            deloadConfig = DeloadConfig(failedSessionsThreshold = 2, completedSessionsInterval = null)
        )

        val decision = kotlinx.coroutines.runBlocking { service.computeSessionDecision(exercise) }

        assertEquals(ProgressionState.DELOAD, decision.progressionState)
        assertFalse(decision.shouldLoadLastSuccessfulSession)
    }

    @Test
    fun computeSessionDecision_completedIntervalHit_producesDeload() {
        val exerciseId = UUID.randomUUID()
        val exercise = testExercise(id = exerciseId)
        kotlinx.coroutines.runBlocking {
            database.exerciseInfoDao().insert(
                ExerciseInfo(
                    id = exerciseId,
                    bestSession = exerciseSessionSnapshotFromSets(emptyList()),
                    lastSuccessfulSession = exerciseSessionSnapshotFromSets(
                        listOf(WeightSet(UUID.randomUUID(), 10, 80.0))
                    ),
                    successfulSessionCounter = 1u,
                    sessionFailedCounter = 0u,
                    lastSessionWasDeload = false,
                    completedSessionsSinceDeload = 3u
                )
            )
        }
        val service = testService(
            deloadConfig = DeloadConfig(failedSessionsThreshold = null, completedSessionsInterval = 3)
        )

        val decision = kotlinx.coroutines.runBlocking { service.computeSessionDecision(exercise) }

        assertEquals(ProgressionState.DELOAD, decision.progressionState)
    }

    @Test
    fun computeSessionDecision_deloadWinsOverRetry_whenBothApply() {
        val exerciseId = UUID.randomUUID()
        val exercise = testExercise(id = exerciseId)
        kotlinx.coroutines.runBlocking {
            database.exerciseInfoDao().insert(
                ExerciseInfo(
                    id = exerciseId,
                    bestSession = exerciseSessionSnapshotFromSets(emptyList()),
                    lastSuccessfulSession = exerciseSessionSnapshotFromSets(
                        listOf(WeightSet(UUID.randomUUID(), 10, 80.0))
                    ),
                    successfulSessionCounter = 0u,
                    sessionFailedCounter = 3u,
                    lastSessionWasDeload = false,
                    completedSessionsSinceDeload = 0u
                )
            )
        }
        val service = testService(
            deloadConfig = DeloadConfig(failedSessionsThreshold = 2, completedSessionsInterval = null)
        )

        val decision = kotlinx.coroutines.runBlocking { service.computeSessionDecision(exercise) }

        assertEquals(ProgressionState.DELOAD, decision.progressionState)
        assertFalse(decision.shouldLoadLastSuccessfulSession)
    }

    @Test
    fun computeSessionDecision_afterDeload_loadsLastSuccessfulSession_andDoesNotDeloadAgain() {
        val exerciseId = UUID.randomUUID()
        val lastSuccessfulSession = exerciseSessionSnapshotFromSets(
            listOf(WeightSet(UUID.randomUUID(), 8, 82.5))
        )
        val exercise = testExercise(id = exerciseId)
        kotlinx.coroutines.runBlocking {
            database.exerciseInfoDao().insert(
                ExerciseInfo(
                    id = exerciseId,
                    bestSession = lastSuccessfulSession,
                    lastSuccessfulSession = lastSuccessfulSession,
                    successfulSessionCounter = 0u,
                    sessionFailedCounter = 3u,
                    lastSessionWasDeload = true,
                    completedSessionsSinceDeload = 0u
                )
            )
        }
        val service = testService(
            deloadConfig = DeloadConfig(failedSessionsThreshold = 2, completedSessionsInterval = null)
        )

        val decision = kotlinx.coroutines.runBlocking { service.computeSessionDecision(exercise) }

        assertEquals(ProgressionState.PROGRESS, decision.progressionState)
        assertTrue(decision.shouldLoadLastSuccessfulSession)
        assertEquals(lastSuccessfulSession, decision.lastSuccessfulSession)
    }

    @Test
    fun generateProgressions_resolvedDeloadOptions_changeDeloadPlan() {
        val equipment = Dumbbell(
            id = UUID.randomUUID(),
            name = "DB",
            availableDumbbells = listOf(BaseWeight(5.0), BaseWeight(10.0), BaseWeight(15.0), BaseWeight(20.0))
        )
        val exerciseId = UUID.randomUUID()
        val exercise = testExercise(
            id = exerciseId,
            equipmentId = equipment.id,
            deloadWeightFactor = 0.8,
            deloadRepsDrop = 3,
            deloadCutSetsTo = 2
        ).copy(
            sets = listOf(
                WeightSet(UUID.randomUUID(), 12, 20.0),
                WeightSet(UUID.randomUUID(), 10, 20.0),
                WeightSet(UUID.randomUUID(), 8, 20.0)
            )
        )
        val workout = Workout(
            id = UUID.randomUUID(),
            name = "Workout",
            description = "",
            workoutComponents = listOf(exercise),
            order = 0,
            creationDate = LocalDate.now(),
            globalId = UUID.randomUUID(),
            type = 0
        )
        kotlinx.coroutines.runBlocking {
            database.exerciseInfoDao().insert(
                ExerciseInfo(
                    id = exerciseId,
                    bestSession = exerciseSessionSnapshotFromSets(exercise.sets),
                    lastSuccessfulSession = exerciseSessionSnapshotFromSets(exercise.sets),
                    successfulSessionCounter = 0u,
                    sessionFailedCounter = 2u,
                    lastSessionWasDeload = false
                )
            )
        }
        val service = testService(
            workoutStore = testWorkoutStore(
                equipments = listOf(equipment),
                deloadConfig = DeloadConfig(failedSessionsThreshold = 2, completedSessionsInterval = null)
            )
        )

        val result = kotlinx.coroutines.runBlocking {
            service.generateProgressions(
                selectedWorkout = workout,
                bodyWeightKg = 80.0,
                getEquipmentById = { id -> if (id == equipment.id) equipment else null },
                getWeightByEquipment = { loadedEquipment -> loadedEquipment?.getWeightsCombinations() ?: emptySet() },
                weightsByEquipment = mutableMapOf()
            )
        }

        val (plan, state) = result.progressionByExerciseId.getValue(exerciseId)
        assertEquals(ProgressionState.DELOAD, state)
        assertEquals(2, plan.sets.size)
        assertTrue(plan.sets.all { it.weight == 15.0 })
        assertEquals(listOf(9, 7), plan.sets.map { it.reps })
    }

    @Test
    fun generateProgressions_restOnlyExercise_isSkippedWithoutCrashingHydration() = kotlinx.coroutines.runBlocking {
        val exercise = testExercise().copy(
            sets = listOf(RestSet(UUID.randomUUID(), 60))
        )
        val workout = Workout(
            id = UUID.randomUUID(),
            name = "Workout",
            description = "",
            workoutComponents = listOf(exercise),
            order = 0,
            creationDate = LocalDate.now(),
            globalId = UUID.randomUUID(),
            type = 0
        )
        val service = testService()

        val result = service.generateProgressions(
            selectedWorkout = workout,
            bodyWeightKg = 80.0,
            getEquipmentById = { null },
            getWeightByEquipment = { emptySet() },
            weightsByEquipment = mutableMapOf()
        )

        assertTrue(result.progressionByExerciseId.isEmpty())
    }

    @Test
    fun generateProgressions_restPauseOnlyExercise_isSkippedWithoutCrashingHydration() =
        kotlinx.coroutines.runBlocking {
            val exercise = testExercise().copy(
                sets = listOf(
                    WeightSet(
                        id = UUID.randomUUID(),
                        reps = 8,
                        weight = 80.0,
                        subCategory = SetSubCategory.RestPauseSet
                    )
                )
            )
            val workout = Workout(
                id = UUID.randomUUID(),
                name = "Workout",
                description = "",
                workoutComponents = listOf(exercise),
                order = 0,
                creationDate = LocalDate.now(),
                globalId = UUID.randomUUID(),
                type = 0
            )

            val result = testService().generateProgressions(
                selectedWorkout = workout,
                bodyWeightKg = 80.0,
                getEquipmentById = { null },
                getWeightByEquipment = { setOf(80.0) },
                weightsByEquipment = mutableMapOf()
            )

            assertTrue(result.progressionByExerciseId.isEmpty())
        }

    @Test
    fun generateProgressions_warmupSetIsNotTreatedAsWorkSet() = kotlinx.coroutines.runBlocking {
        val exercise = testExercise().copy(
            sets = listOf(
                WeightSet(
                    id = UUID.randomUUID(),
                    reps = 10,
                    weight = 40.0,
                    subCategory = SetSubCategory.WarmupSet
                ),
                WeightSet(id = UUID.randomUUID(), reps = 8, weight = 80.0)
            )
        )
        val workout = Workout(
            id = UUID.randomUUID(),
            name = "Workout",
            description = "",
            workoutComponents = listOf(exercise),
            order = 0,
            creationDate = LocalDate.now(),
            globalId = UUID.randomUUID(),
            type = 0
        )

        val result = testService().generateProgressions(
            selectedWorkout = workout,
            bodyWeightKg = 80.0,
            getEquipmentById = { null },
            getWeightByEquipment = { setOf(80.0) },
            weightsByEquipment = mutableMapOf()
        )

        val (plan, state) = result.progressionByExerciseId.getValue(exercise.id)
        assertEquals(ProgressionState.PROGRESS, state)
        assertEquals("Only the work set may feed progression", 1, plan.sets.size)
        assertEquals(80.0, plan.sets.single().weight, 0.001)
    }

    @Test
    fun generateProgressions_disabledSuperset_isIgnoredConsistently() = kotlinx.coroutines.runBlocking {
        val exercise = testExercise()
        val superset = Superset(
            id = UUID.randomUUID(),
            enabled = false,
            exercises = listOf(exercise),
            restSecondsByExercise = emptyMap()
        )
        val workout = Workout(
            id = UUID.randomUUID(),
            name = "Workout",
            description = "",
            workoutComponents = listOf(superset),
            order = 0,
            creationDate = LocalDate.now(),
            globalId = UUID.randomUUID(),
            type = 0
        )
        val service = testService()

        val result = service.generateProgressions(
            selectedWorkout = workout,
            bodyWeightKg = 80.0,
            getEquipmentById = { null },
            getWeightByEquipment = { emptySet() },
            weightsByEquipment = mutableMapOf()
        )

        assertTrue(result.progressionByExerciseId.isEmpty())
    }

    private fun testService(
        workoutStore: WorkoutStore = testWorkoutStore(),
        deloadConfig: DeloadConfig = workoutStore.deloadConfig,
    ): WorkoutProgressionService {
        val resolvedStore = workoutStore.copy(deloadConfig = deloadConfig)
        return WorkoutProgressionService(
            exerciseInfoDao = { database.exerciseInfoDao() },
            setHistoryDao = { database.setHistoryDao() },
            workoutHistoryDao = { database.workoutHistoryDao() },
            exerciseSessionProgressionDao = { database.exerciseSessionProgressionDao() },
            workoutStoreProvider = { resolvedStore }
        )
    }

    private fun testWorkoutStore(
        equipments: List<com.gabstra.myworkoutassistant.shared.equipments.WeightLoadedEquipment> = emptyList(),
        deloadConfig: DeloadConfig = DeloadConfig(),
    ): WorkoutStore {
        return WorkoutStore(
            workouts = emptyList(),
            equipments = equipments,
            accessoryEquipments = emptyList(),
            workoutPlans = emptyList(),
            birthDateYear = 1990,
            weightKg = 80.0,
            progressionPercentageAmount = 0.1,
            deloadConfig = deloadConfig
        )
    }

    private fun testExercise(
        id: UUID = UUID.randomUUID(),
        equipmentId: UUID? = UUID.randomUUID(),
        deloadFailedSessionsThreshold: Int? = null,
        deloadCompletedSessionsInterval: Int? = null,
        deloadWeightFactor: Double? = null,
        deloadRepsDrop: Int? = null,
        deloadCutSetsTo: Int? = null,
    ): Exercise {
        return Exercise(
            id = id,
            enabled = true,
            name = "Bench",
            notes = "",
            sets = listOf(WeightSet(UUID.randomUUID(), 10, 80.0)),
            exerciseType = ExerciseType.WEIGHT,
            minReps = 6,
            maxReps = 12,
            lowerBoundMaxHRPercent = null,
            upperBoundMaxHRPercent = null,
            equipmentId = equipmentId,
            bodyWeightPercentage = null,
            progressionMode = ProgressionMode.DOUBLE_PROGRESSION,
            deloadFailedSessionsThreshold = deloadFailedSessionsThreshold,
            deloadCompletedSessionsInterval = deloadCompletedSessionsInterval,
            deloadWeightFactor = deloadWeightFactor,
            deloadRepsDrop = deloadRepsDrop,
            deloadCutSetsTo = deloadCutSetsTo
        )
    }
}
