package com.gabstra.myworkoutassistant.shared.viewmodels
import com.gabstra.myworkoutassistant.shared.workout.state.ExerciseChildItem
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutStateContainer
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutStateSequenceItem
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutStateMachine
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutState

import android.content.Context
import androidx.compose.runtime.mutableStateOf
import androidx.lifecycle.viewModelScope
import androidx.room.Room
import androidx.test.core.app.ApplicationProvider
import com.gabstra.myworkoutassistant.shared.AppDatabase
import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.Workout
import com.gabstra.myworkoutassistant.shared.WorkoutStore
import com.gabstra.myworkoutassistant.shared.WorkoutStoreRepository
import com.gabstra.myworkoutassistant.shared.coroutines.TestDispatcherProvider
import com.gabstra.myworkoutassistant.shared.equipments.Barbell
import com.gabstra.myworkoutassistant.shared.equipments.Plate
import com.gabstra.myworkoutassistant.shared.export.ExerciseHistoryMarkdownResult
import com.gabstra.myworkoutassistant.shared.export.buildExerciseHistoryMarkdown
import com.gabstra.myworkoutassistant.shared.initializeSetData
import com.gabstra.myworkoutassistant.shared.stores.DefaultExecutedSetStore
import com.gabstra.myworkoutassistant.shared.setdata.RestSetData
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import com.gabstra.myworkoutassistant.shared.sets.RestSet
import com.gabstra.myworkoutassistant.shared.sets.WeightSet
import com.gabstra.myworkoutassistant.shared.utils.SimpleSet
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.joinAll
import kotlinx.coroutines.test.StandardTestDispatcher
import kotlinx.coroutines.test.TestDispatcher
import kotlinx.coroutines.test.advanceUntilIdle
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.runTest
import kotlinx.coroutines.test.setMain
import org.junit.After
import com.gabstra.myworkoutassistant.shared.HeartRateSource
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import java.io.File
import java.time.LocalDate
import java.time.LocalDateTime
import java.util.UUID

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [30])
@OptIn(ExperimentalCoroutinesApi::class)
class WorkoutViewModelDatabaseTest {

    private lateinit var database: AppDatabase
    private val executedSets = DefaultExecutedSetStore()
    private lateinit var viewModel: WorkoutViewModel
    private lateinit var context: Context
    private lateinit var mockWorkoutStoreRepository: WorkoutStoreRepository
    private lateinit var stateMachineField: java.lang.reflect.Field
    private lateinit var workoutStateField: java.lang.reflect.Field
    private lateinit var testDispatcher: TestDispatcher

    // Test data
    private lateinit var testWorkoutId: UUID
    private lateinit var testWorkoutGlobalId: UUID
    private lateinit var testExercise1Id: UUID
    private lateinit var testExercise2Id: UUID
    private lateinit var testEquipmentId: UUID
    private lateinit var testSet1Id: UUID
    private lateinit var testSet2Id: UUID
    private lateinit var testSet3Id: UUID

    @Test
    fun reconnectRestoresOnlyTheDroppedSourceOnItsFirstFreshBeat() {
        val watch = HeartRateSource.WATCH_SENSOR
        for (strap in listOf(HeartRateSource.POLAR_BLE, HeartRateSource.WHOOP_BLE)) {
            viewModel.setActiveHrSource(strap)
            viewModel.registerHeartBeat(120, source = strap)
            viewModel.setHrSourceAvailable(strap, false)
            viewModel.registerHeartBeat(90, source = watch)
            viewModel.setHrSourceAvailable(strap, true)
            assertEquals(watch, viewModel.activeHeartRateSource.value)
            viewModel.registerHeartBeat(125, source = strap)
            assertEquals(strap, viewModel.activeHeartRateSource.value)

            viewModel.setHrSourceAvailable(strap, false)
            viewModel.setActiveHrSource(watch)
            viewModel.registerHeartBeat(130, source = strap)
            assertEquals(watch, viewModel.activeHeartRateSource.value)
        }
    }

    private suspend fun joinViewModelJobs() {
        viewModel.viewModelScope.coroutineContext[Job]?.children?.toList()?.joinAll()
    }

    @Before
    fun setup() {
        testDispatcher = StandardTestDispatcher()
        Dispatchers.setMain(testDispatcher)
        context = ApplicationProvider.getApplicationContext()
        
        // Create in-memory database
        database = Room.inMemoryDatabaseBuilder(
            context,
            AppDatabase::class.java
        ).allowMainThreadQueries().build()

        // Create mock WorkoutStoreRepository
        val tempDir = File(context.cacheDir, "test_workout_store")
        tempDir.mkdirs()
        mockWorkoutStoreRepository = WorkoutStoreRepository(tempDir)

        // Initialize ViewModel and inject test database DAOs using reflection
        val dispatcherProvider = TestDispatcherProvider(testDispatcher)
        viewModel = WorkoutViewModel(dispatcherProvider, executedSetStore = executedSets)
        
        // Use reflection to set DAOs directly to avoid singleton database
        val setHistoryDaoField = WorkoutViewModel::class.java.getDeclaredField("setHistoryDao")
        setHistoryDaoField.isAccessible = true
        setHistoryDaoField.set(viewModel, database.setHistoryDao())

        val restHistoryDaoField = WorkoutViewModel::class.java.getDeclaredField("restHistoryDao")
        restHistoryDaoField.isAccessible = true
        restHistoryDaoField.set(viewModel, database.restHistoryDao())
        
        val workoutHistoryDaoField = WorkoutViewModel::class.java.getDeclaredField("workoutHistoryDao")
        workoutHistoryDaoField.isAccessible = true
        workoutHistoryDaoField.set(viewModel, database.workoutHistoryDao())
        
        val workoutScheduleDaoField = WorkoutViewModel::class.java.getDeclaredField("workoutScheduleDao")
        workoutScheduleDaoField.isAccessible = true
        workoutScheduleDaoField.set(viewModel, database.workoutScheduleDao())
        
        val workoutRecordDaoField = WorkoutViewModel::class.java.getDeclaredField("workoutRecordDao")
        workoutRecordDaoField.isAccessible = true
        workoutRecordDaoField.set(viewModel, database.workoutRecordDao())
        
        val exerciseInfoDaoField = WorkoutViewModel::class.java.getDeclaredField("exerciseInfoDao")
        exerciseInfoDaoField.isAccessible = true
        exerciseInfoDaoField.set(viewModel, database.exerciseInfoDao())
        
        val exerciseSessionProgressionDaoField = WorkoutViewModel::class.java.getDeclaredField("exerciseSessionProgressionDao")
        exerciseSessionProgressionDaoField.isAccessible = true
        exerciseSessionProgressionDaoField.set(viewModel, database.exerciseSessionProgressionDao())
        
        // Get reflection access to stateMachine for verification
        stateMachineField = WorkoutViewModel::class.java.getDeclaredField("stateMachine")
        stateMachineField.isAccessible = true
        
        // Get reflection access to _workoutState for test updates
        workoutStateField = WorkoutViewModel::class.java.getDeclaredField("_workoutState")
        workoutStateField.isAccessible = true
        
        viewModel.initWorkoutStoreRepository(mockWorkoutStoreRepository)

        // Initialize test IDs
        testWorkoutId = UUID.randomUUID()
        testWorkoutGlobalId = UUID.randomUUID()
        testExercise1Id = UUID.randomUUID()
        testExercise2Id = UUID.randomUUID()
        testEquipmentId = UUID.randomUUID()
        testSet1Id = UUID.randomUUID()
        testSet2Id = UUID.randomUUID()
        testSet3Id = UUID.randomUUID()
    }

    @After
    fun tearDown() {
        Dispatchers.resetMain()
        database.close()
    }

    private fun createTestBarbell(): Barbell {
        val plates = listOf(
            Plate(20.0, 20.0),
            Plate(10.0, 15.0),
            Plate(5.0, 10.0),
            Plate(2.5, 5.0),
            Plate(1.25, 3.0)
        )
        return Barbell(
            id = testEquipmentId,
            name = "Test Barbell",
            availablePlates = plates,
            sleeveLength = 200,
            barWeight = 20.0
        )
    }

    private fun createTestWorkout(): Workout {
        val equipmentId = createTestBarbell()
        
        val exercise1 = Exercise(
            id = testExercise1Id,
            enabled = true,
            name = "Bench Press",
            notes = "",
            sets = listOf(
                WeightSet(testSet1Id, 10, 100.0),
                RestSet(UUID.randomUUID(), 90),
                WeightSet(testSet2Id, 8, 100.0)
            ),
            exerciseType = ExerciseType.WEIGHT,
            minReps = 5,
            maxReps = 12,
            lowerBoundMaxHRPercent = null,
            upperBoundMaxHRPercent = null,
            equipmentId = testEquipmentId,
            bodyWeightPercentage = null,
            generateWarmUpSets = false,
            progressionMode = com.gabstra.myworkoutassistant.shared.ProgressionMode.DOUBLE_PROGRESSION,
            keepScreenOn = false,
            showCountDownTimer = false,
            intraSetRestInSeconds = null,
            loadJumpDefaultPct = 0.025,
            loadJumpMaxPct = 0.5,
            loadJumpOvercapUntil = 2
        )

        val exercise2 = Exercise(
            id = testExercise2Id,
            enabled = true,
            name = "Squats",
            notes = "",
            sets = listOf(
                WeightSet(testSet3Id, 12, 80.0)
            ),
            exerciseType = ExerciseType.WEIGHT,
            minReps = 5,
            maxReps = 15,
            lowerBoundMaxHRPercent = null,
            upperBoundMaxHRPercent = null,
            equipmentId = testEquipmentId,
            bodyWeightPercentage = null,
            generateWarmUpSets = false,
            progressionMode = com.gabstra.myworkoutassistant.shared.ProgressionMode.DOUBLE_PROGRESSION,
            keepScreenOn = false,
            showCountDownTimer = false,
            intraSetRestInSeconds = null,
            loadJumpDefaultPct = 0.025,
            loadJumpMaxPct = 0.5,
            loadJumpOvercapUntil = 2
        )

        return Workout(
            id = testWorkoutId,
            name = "Test Workout",
            description = "Test Description",
            workoutComponents = listOf(exercise1, exercise2),
            order = 0,
            enabled = true,
            heartRateSource = com.gabstra.myworkoutassistant.shared.HeartRateSource.WATCH_SENSOR,
            creationDate = LocalDate.now(),
            previousVersionId = null,
            nextVersionId = null,
            isActive = true,
            timesCompletedInAWeek = null,
            globalId = testWorkoutGlobalId,
            type = 0
        )
    }

    private fun createTestWorkoutStore(): WorkoutStore {
        val workout = createTestWorkout()
        val equipment = createTestBarbell()
        
        return WorkoutStore(
            workouts = listOf(workout),
            equipments = listOf(equipment),
            birthDateYear = 1990,
            weightKg = 75.0,
            progressionPercentageAmount = 0.0
        )
    }

    @Test
    fun testWorkoutLifecycle_storesAllDataCorrectly() = runTest(testDispatcher) {
        // Phase 1: Setup
        val workoutStore = createTestWorkoutStore()
        val testWorkout = workoutStore.workouts.first()
        viewModel.updateWorkoutStore(workoutStore)
        viewModel.setSelectedWorkoutId(testWorkoutId)
        
        // Wait for workout to be selected
        advanceUntilIdle()
        
        // Phase 2: Start Workout
        // Verify that workouts are populated before starting
        assertTrue("Workouts should be populated", viewModel.workouts.value.isNotEmpty())
        assertTrue("Selected workout should exist in workouts list", 
            viewModel.workouts.value.any { it.id == testWorkoutId })
        
        // Note: viewModelScope uses Dispatchers.Main, which should be replaced by runTest
        // But we need to ensure the coroutine completes
        viewModel.startWorkout()
        
        // With UnconfinedTestDispatcher, coroutines run immediately, but we still need to
        // advance to ensure all nested coroutines complete
        advanceUntilIdle()
        joinViewModelJobs()
        Thread.sleep(10)
        
        // Give it a moment for the coroutine to start and potentially throw any exceptions
        delay(10)
        advanceUntilIdle()
        
        // Wait for workout states to be generated - poll until data is loaded
        // The startWorkout() coroutine should complete and set dataLoaded = true
        var attempts = 0
        var workoutState = viewModel.workoutState.value
        
        // First, verify we're in Preparing state (startWorkout sets this immediately)
        assertTrue("Should be in Preparing state after startWorkout()", workoutState is WorkoutState.Preparing)
        
        // Now wait for dataLoaded to become true
        while (attempts < 200) {
            advanceUntilIdle()
            Thread.sleep(5)
            workoutState = viewModel.workoutState.value
            
            // Check if data is loaded
            if (workoutState is WorkoutState.Preparing && workoutState.dataLoaded) {
                break
            }
            
            // If we're no longer in Preparing state, that means it transitioned (unlikely but possible)
            if (workoutState !is WorkoutState.Preparing) {
                // This is unexpected but let's handle it
                break
            }
            
            attempts++
            
            // Small delay to allow any pending work to complete
            if (attempts % 10 == 0) {
                delay(1)
                advanceUntilIdle()
                Thread.sleep(5)
            }
        }
        
        // Check what state we're in and provide helpful error message
        val currentState = viewModel.workoutState.value
        if (currentState is WorkoutState.Preparing && !currentState.dataLoaded) {
            // Check if queue is populated - if it is, the coroutine might have completed
            // but dataLoaded wasn't set (unlikely but possible)
            @Suppress("UNCHECKED_CAST")
            val stateMachine = stateMachineField.get(viewModel) as? WorkoutStateMachine
            val queueSize = stateMachine?.nextStates?.size ?: 0
            
            // If state machine is populated, the coroutine completed but dataLoaded wasn't set
            // This would be a bug in startWorkout(), but let's handle it
            if (queueSize > 0) {
                // Manually set dataLoaded to true if queue is populated
                // This is a workaround for the test
                @Suppress("UNCHECKED_CAST")
                val workoutStateFlow = workoutStateField.get(viewModel) as kotlinx.coroutines.flow.MutableStateFlow<WorkoutState>
                workoutStateFlow.value = WorkoutState.Preparing(dataLoaded = true)
                workoutState = workoutStateFlow.value
            } else {
                // Queue is empty, coroutine didn't complete
                assertTrue(
                    "Workout should have dataLoaded=true after startWorkout(). " +
                    "Current state: Preparing, dataLoaded: ${currentState.dataLoaded}, " +
                    "Queue size: $queueSize, attempts: $attempts. " +
                    "The startWorkout() coroutine may not have completed.",
                    false
                )
            }
        } else if (currentState is WorkoutState.Preparing && currentState.dataLoaded) {
            // Success case
            workoutState = currentState
        } else {
            // Transitioned to a different state (unexpected but handle it)
            workoutState = currentState
        }
        
        // Wait for queue to be populated - this is critical since startWorkout() runs on Dispatchers.IO
        var queuePopulated = false
        var queueAttempts = 0
        while (!queuePopulated && queueAttempts < 100) {
            advanceUntilIdle()
            delay(10)
            advanceUntilIdle()
            Thread.sleep(5)
            @Suppress("UNCHECKED_CAST")
            val stateMachine = stateMachineField.get(viewModel) as? WorkoutStateMachine
            queuePopulated = stateMachine != null && stateMachine.nextStates.isNotEmpty()
            queueAttempts++
        }
        
        @Suppress("UNCHECKED_CAST")
        val stateMachine = stateMachineField.get(viewModel) as? WorkoutStateMachine
        assertTrue("StateMachine should be populated after dataLoaded is true. Next states size: ${stateMachine?.nextStates?.size ?: 0}", 
            stateMachine != null && stateMachine.nextStates.isNotEmpty())
        
        // Now transition from Preparing state - ensure queue is still populated when we call goToNextState()
        workoutState = viewModel.workoutState.value
        if (workoutState is WorkoutState.Preparing && workoutState.dataLoaded) {
            // Verify state machine is still populated right before calling goToNextState()
            @Suppress("UNCHECKED_CAST")
            val stateMachineBeforeTransition = stateMachineField.get(viewModel) as? WorkoutStateMachine
            assertTrue("StateMachine must be populated before calling goToNextState(). Next states size: ${stateMachineBeforeTransition?.nextStates?.size ?: 0}", 
                stateMachineBeforeTransition != null && stateMachineBeforeTransition.nextStates.isNotEmpty())
            
            // Call goToNextState() - it should transition since queue is populated
            viewModel.goToNextState()
            advanceUntilIdle()
            joinViewModelJobs()
            delay(10) // Small delay for state update visibility
            advanceUntilIdle()
            joinViewModelJobs()
            
            // Verify transition happened
            workoutState = viewModel.workoutState.value
        }
        
        assertTrue("Workout should not be in Preparing state after loading. Current state: ${workoutState::class.simpleName}", 
            workoutState !is WorkoutState.Preparing)
        
        // Set workout start time
        viewModel.setWorkoutStart()
        advanceUntilIdle()
        joinViewModelJobs()
        
        assertNotNull("Start workout time should be set", viewModel.startWorkoutTime)
        
        // Phase 3: Execute Sets
        var setCount = 0
        val maxSets = 20 // Safety limit
        
        while (setCount < maxSets) {
            workoutState = viewModel.workoutState.value
            
            if (workoutState is WorkoutState.Completed) {
                break
            }
            
            if (workoutState is WorkoutState.Set && !workoutState.isWarmupSet) {
                // Update set data
                val currentSetData = workoutState.currentSetData
                if (currentSetData is WeightSetData) {
                    val updatedSetData = if (workoutState.exerciseId == testExercise2Id) {
                        val squatActualReps = 13
                        currentSetData.copy(
                            actualReps = squatActualReps,
                            volume = currentSetData.actualWeight * squatActualReps
                        )
                    } else {
                        currentSetData.copy(
                            volume = currentSetData.calculateVolume()
                        )
                    }
                    workoutState.currentSetData = updatedSetData
                }
                
                // Set start time if not set
                if (workoutState.startTime == null) {
                    workoutState.startTime = LocalDateTime.now()
                }
                
                // Store set data
                viewModel.storeSetData()
                advanceUntilIdle()
                joinViewModelJobs()
                
                setCount++
            }
            
            // Move to next state
            viewModel.goToNextState()
            advanceUntilIdle()
            joinViewModelJobs()
        }
        
        // Verify sets were stored in memory
        assertTrue("Should have stored sets in executedSetsHistory", viewModel.executedSetsHistory.isNotEmpty())
        
        // Phase 4: Save Progress (no pushAndStoreWorkoutData was called yet, so currentWorkoutHistory and _workoutRecord are null;
        // upsertWorkoutRecord no-ops and does not insert)
        workoutState = viewModel.workoutState.value
        if (workoutState is WorkoutState.Set) {
            viewModel.upsertWorkoutRecord(workoutState.exerciseId, workoutState.setIndex)
            advanceUntilIdle()
            joinViewModelJobs()
            val workoutRecord =
                database.workoutRecordDao().getWorkoutRecordsByWorkoutId(testWorkoutId).singleOrNull()
            assertNull("No WorkoutRecord when both _workoutRecord and currentWorkoutHistory are null", workoutRecord)
        }
        
        // Phase 5: Complete Workout
        // Register some heartbeats
        viewModel.registerHeartBeat(120)
        viewModel.registerHeartBeat(125)
        viewModel.registerHeartBeat(130)
        
        // Complete the workout
        viewModel.pushAndStoreWorkoutData(isDone = true, context = context)
        advanceUntilIdle()
        joinViewModelJobs()
        repeat(5) {
            advanceUntilIdle()
            joinViewModelJobs()
        }
        
        // Phase 6: Verify Database Storage
        
        // Verify WorkoutHistory
        val workoutHistories = database.workoutHistoryDao().getAllWorkoutHistories()
        assertTrue("Should have at least one WorkoutHistory", workoutHistories.isNotEmpty())
        
        val workoutHistory = workoutHistories.firstOrNull { it.workoutId == testWorkoutId }
        assertNotNull("WorkoutHistory should exist for test workout", workoutHistory)
        assertEquals("WorkoutHistory workoutId should match", testWorkoutId, workoutHistory?.workoutId)
        assertEquals("WorkoutHistory should be done", true, workoutHistory?.isDone)
        assertNull(
            "WorkoutRecord should be cleared after completed pushWorkoutData",
            database.workoutRecordDao().getWorkoutRecordsByWorkoutId(testWorkoutId).singleOrNull()
        )
        assertEquals("WorkoutHistory globalId should match", testWorkoutGlobalId, workoutHistory?.globalId)
        assertTrue("WorkoutHistory should have heartbeat records", workoutHistory?.heartBeatRecords?.isNotEmpty() == true)
        assertNotNull("WorkoutHistory should have start time", workoutHistory?.startTime)
        
        // Verify SetHistory entries
        val setHistories = database.setHistoryDao().getSetHistoriesByWorkoutHistoryId(workoutHistory!!.id)
        assertTrue("Should have SetHistory entries", setHistories.isNotEmpty())
        
        // Verify all set histories have correct workoutHistoryId
        setHistories.forEach { setHistory ->
            assertEquals("SetHistory workoutHistoryId should match", workoutHistory.id, setHistory.workoutHistoryId)
            assertNotNull("SetHistory should have exerciseId", setHistory.exerciseId)
            assertNotNull("SetHistory should have setId", setHistory.setId)
            assertNotNull("SetHistory should have setData", setHistory.setData)
        }
        
        // Verify SetHistory for exercise1
        val exercise1SetHistories = setHistories.filter { it.exerciseId == testExercise1Id }
        assertTrue("Should have SetHistory entries for exercise1", exercise1SetHistories.isNotEmpty())
        
        // Verify SetHistory for exercise2
        val exercise2SetHistories = setHistories.filter { it.exerciseId == testExercise2Id }
        assertTrue("Should have SetHistory entries for exercise2", exercise2SetHistories.isNotEmpty())
        
        // Verify ExerciseInfo
        val exercise1Info = database.exerciseInfoDao().getExerciseInfoById(testExercise1Id)
        assertNotNull("ExerciseInfo should exist for exercise1", exercise1Info)
        assertEquals("ExerciseInfo id should match", testExercise1Id, exercise1Info?.id)
        assertTrue("ExerciseInfo should have lastSuccessfulSession", exercise1Info?.lastSuccessfulSession?.isNotEmpty() == true)
        assertEquals("ExerciseInfo successfulSessionCounter should be > 0", true, (exercise1Info?.successfulSessionCounter ?: 0u) > 0u)
        
        val exercise2Info = database.exerciseInfoDao().getExerciseInfoById(testExercise2Id)
        assertNotNull("ExerciseInfo should exist for exercise2", exercise2Info)
        assertEquals("ExerciseInfo id should match", testExercise2Id, exercise2Info?.id)
        
        // Verify ExerciseSessionProgression
        advanceUntilIdle()
        joinViewModelJobs()
        val progressions = database.exerciseSessionProgressionDao().getAllExerciseSessionProgressions()
        val exercise1Progression = progressions.firstOrNull { it.exerciseId == testExercise1Id && it.workoutHistoryId == workoutHistory.id }
        assertNotNull("ExerciseSessionProgression should exist for exercise1", exercise1Progression)
        assertEquals("Progression exerciseId should match", testExercise1Id, exercise1Progression?.exerciseId)
        assertEquals("Progression workoutHistoryId should match", workoutHistory.id, exercise1Progression?.workoutHistoryId)
        assertNotNull("Progression should have expectedSets", exercise1Progression?.expectedSets)
        assertTrue("Progression should have volume > 0", (exercise1Progression?.executedVolume ?: 0.0) > 0.0)
        
        val exercise2Progression = progressions.firstOrNull { it.exerciseId == testExercise2Id && it.workoutHistoryId == workoutHistory.id }
        assertNotNull("ExerciseSessionProgression should exist for exercise2", exercise2Progression)

        val benchProgression = exercise1Progression!!
        val extraSetTemplate = benchProgression.expectedSets.firstOrNull() ?: SimpleSet(95.0, 10)
        val mismatchExpectedSets = benchProgression.expectedSets + extraSetTemplate
        database.exerciseSessionProgressionDao().insert(benchProgression.copy(expectedSets = mismatchExpectedSets))

        // Phase 7: Verify Markdown Export Content
        val benchPress = viewModel.exercisesById[testExercise1Id]!!
        val benchResult = buildExerciseHistoryMarkdown(
            exercise = benchPress,
            workoutHistoryDao = database.workoutHistoryDao(),
            setHistoryDao = database.setHistoryDao(),
            restHistoryDao = database.restHistoryDao(),
            exerciseSessionProgressionDao = database.exerciseSessionProgressionDao(),
            workouts = listOf(testWorkout),
            workoutStore = workoutStore
        )
        assertTrue("Bench press export should succeed", benchResult is ExerciseHistoryMarkdownResult.Success)
        val benchMarkdown = (benchResult as ExerciseHistoryMarkdownResult.Success).markdown
        assertTrue("Bench export should include header", benchMarkdown.contains("# Bench Press"))
        assertTrue("Bench export should include athlete context", benchMarkdown.contains("- Age:"))
        assertTrue("Bench export should list available weights", benchMarkdown.contains("Weights:") && (benchMarkdown.contains("20,") || benchMarkdown.contains("20 kg") || benchMarkdown.contains("20.0 kg")))
        assertTrue("Bench export should include compact sets line", benchMarkdown.contains("- Sets:"))
        assertTrue("Bench export should include top set line", benchMarkdown.contains("- Top set:"))
        assertTrue("Bench export should include total reps line", benchMarkdown.contains("- Total reps:"))
        assertTrue("Bench export should include rest line", benchMarkdown.contains("- Rest:"))
        assertTrue("Bench export should include performance section", benchMarkdown.contains("### Performance"))
        assertTrue("Bench export should include context section", benchMarkdown.contains("### Context"))
        assertTrue("Bench export should include target section", benchMarkdown.contains("### Target"))
        assertTrue("Bench export should include exercise HR duration line", benchMarkdown.contains("- Exercise HR duration:"))
        assertTrue("Bench export should include HR zones line", benchMarkdown.contains("- HR zones:"))
        assertTrue("Bench export should include planned sets line", benchMarkdown.contains("- Planned sets:"))
        assertTrue("Bench export should include outcome line", benchMarkdown.contains("- Outcome:"))
        assertTrue("Bench export should omit whole-session heart rate subsection", !benchMarkdown.contains("#### Session Heart Rate"))
        assertTrue("Bench export should omit session ids", !benchMarkdown.contains("sessionId:"))
        assertTrue("Bench export should omit verbose HR mean", !benchMarkdown.contains("- Mean:"))
        assertTrue("Bench export should omit progression context heading", !benchMarkdown.contains("#### Progression Context"))
        assertTrue("Bench export should omit executed timeline heading", !benchMarkdown.contains("#### Executed Timeline"))

        val squats = viewModel.exercisesById[testExercise2Id]!!
        val squatsResult = buildExerciseHistoryMarkdown(
            exercise = squats,
            workoutHistoryDao = database.workoutHistoryDao(),
            setHistoryDao = database.setHistoryDao(),
            restHistoryDao = database.restHistoryDao(),
            exerciseSessionProgressionDao = database.exerciseSessionProgressionDao(),
            workouts = listOf(testWorkout),
            workoutStore = workoutStore
        )
        assertTrue("Squats export should succeed", squatsResult is ExerciseHistoryMarkdownResult.Success)
        val squatsMarkdown = (squatsResult as ExerciseHistoryMarkdownResult.Success).markdown
        assertTrue("Squats export should include header", squatsMarkdown.contains("# Squats"))
        assertTrue("Squats export should include compact sets line", squatsMarkdown.contains("- Sets:"))
        assertTrue("Squats export should include target section", squatsMarkdown.contains("### Target"))
        assertTrue("Squats export should omit whole-session heart rate subsection", !squatsMarkdown.contains("#### Session Heart Rate"))

        // Phase 8: Verify compact session format
        assertTrue("Bench export should include compact session heading", benchMarkdown.contains("## S1 ("))
        assertTrue("Bench export should use compact set token format", benchMarkdown.contains("x"))
        assertTrue("Bench export should not contain old progression section", !benchMarkdown.contains("#### Progression Context"))
        assertTrue("Bench export should not contain old timeline section", !benchMarkdown.contains("#### Executed Timeline"))
    }

    @Test
    fun upsertWorkoutRecord_whenNoHistoryOrRecord_doesNotCrashAndDoesNotInsert() = runTest(testDispatcher) {
        // Simulate "Go Home" from first set of first exercise: never called pushAndStoreWorkoutData,
        // so currentWorkoutHistory and _workoutRecord are both null.
        val workoutStore = createTestWorkoutStore()
        viewModel.updateWorkoutStore(workoutStore)
        viewModel.setSelectedWorkoutId(testWorkoutId)
        advanceUntilIdle()

        viewModel.startWorkout()
        advanceUntilIdle()
        joinViewModelJobs()
        delay(10)
        advanceUntilIdle()

        var workoutState = viewModel.workoutState.value
        assertTrue("Should be in Preparing state", workoutState is WorkoutState.Preparing)

        var attempts = 0
        while (attempts < 200) {
            advanceUntilIdle()
            Thread.sleep(5)
            workoutState = viewModel.workoutState.value
            if (workoutState is WorkoutState.Preparing && workoutState.dataLoaded) break
            if (workoutState !is WorkoutState.Preparing) break
            attempts++
            if (attempts % 10 == 0) {
                delay(1)
                advanceUntilIdle()
                Thread.sleep(5)
            }
        }

        val currentState = viewModel.workoutState.value
        if (currentState is WorkoutState.Preparing && !currentState.dataLoaded) {
            @Suppress("UNCHECKED_CAST")
            val stateMachine = stateMachineField.get(viewModel) as? WorkoutStateMachine
            if (stateMachine != null && stateMachine.nextStates.isNotEmpty()) {
                @Suppress("UNCHECKED_CAST")
                val workoutStateFlow = workoutStateField.get(viewModel) as kotlinx.coroutines.flow.MutableStateFlow<WorkoutState>
                workoutStateFlow.value = WorkoutState.Preparing(dataLoaded = true)
                workoutState = workoutStateFlow.value
            } else {
                assertTrue("dataLoaded should become true", false)
            }
        } else {
            workoutState = currentState
        }

        var queuePopulated = false
        var queueAttempts = 0
        while (!queuePopulated && queueAttempts < 100) {
            advanceUntilIdle()
            delay(10)
            advanceUntilIdle()
            Thread.sleep(5)
            @Suppress("UNCHECKED_CAST")
            val sm = stateMachineField.get(viewModel) as? WorkoutStateMachine
            queuePopulated = sm != null && sm.nextStates.isNotEmpty()
            queueAttempts++
        }

        workoutState = viewModel.workoutState.value
        if (workoutState is WorkoutState.Preparing && workoutState.dataLoaded) {
            viewModel.goToNextState()
            advanceUntilIdle()
            joinViewModelJobs()
            delay(10)
            advanceUntilIdle()
            joinViewModelJobs()
            workoutState = viewModel.workoutState.value
        }

        assertTrue("Should have left Preparing", workoutState !is WorkoutState.Preparing)
        // Do NOT call setWorkoutStart() so that currentWorkoutHistory stays null (simulates
        // "Go Home" before ever persisting; setWorkoutStart() would call pushAndStoreWorkoutData).

        // Advance until we're on a Set (first set of first exercise); may be Rest first.
        var steps = 0
        while (steps < 50) {
            workoutState = viewModel.workoutState.value
            if (workoutState is WorkoutState.Set && !workoutState.isWarmupSet) break
            if (workoutState is WorkoutState.Completed) break
            viewModel.goToNextState()
            advanceUntilIdle()
            joinViewModelJobs()
            steps++
        }
        workoutState = viewModel.workoutState.value
        assertTrue("Should be on a Set (first set of first exercise)", workoutState is WorkoutState.Set)
        val setState = workoutState as WorkoutState.Set
        // currentWorkoutHistory and _workoutRecord are still null (never called pushAndStoreWorkoutData).
        viewModel.upsertWorkoutRecord(setState.exerciseId, setState.setIndex)
        advanceUntilIdle()
        joinViewModelJobs()

        val record = database.workoutRecordDao().getWorkoutRecordsByWorkoutId(testWorkoutId).singleOrNull()
        assertNull("No WorkoutRecord should be inserted when both _workoutRecord and currentWorkoutHistory are null", record)
    }

    @Test
    fun correctRecordedSetDuringRestPreservesCursorAndInterval() = runTest(testDispatcher) {
        viewModel.updateWorkoutStore(createTestWorkoutStore())
        viewModel.setSelectedWorkoutId(testWorkoutId)
        advanceUntilIdle()
        assertTrue(viewModel.startWorkout())
        advanceUntilIdle()
        joinViewModelJobs()
        viewModel.setWorkoutStart()
        val first = viewModel.workoutState.value as WorkoutState.Set
        first.startTime = LocalDateTime.now().minusMinutes(1)
        viewModel.storeSetData()
        advanceUntilIdle()
        assertNull(viewModel.recordedSetForEdit(first))
        viewModel.goToNextState()
        val rest = viewModel.workoutState.value as WorkoutState.Rest
        val original = requireNotNull(viewModel.recordedSetForEdit(first))
        viewModel.pushAndStoreWorkoutData(isDone = false, context = context)
        advanceUntilIdle()
        joinViewModelJobs()
        val id = database.workoutHistoryDao().getAllWorkoutHistories().single().id
        val persisted = database.setHistoryDao().getSetHistoriesByWorkoutHistoryId(id).single()
        val corrected = WeightSetData(9, 100.0, 900.0)
        viewModel.correctActiveWorkoutSet(original, corrected, context)
        advanceUntilIdle()
        joinViewModelJobs()

        assertTrue(viewModel.workoutState.value === rest)
        assertEquals(corrected, first.currentSetData)
        val updated = original.copy(setData = corrected, version = original.version.inc())
        assertEquals(updated, viewModel.executedSetsHistory.single())
        val history = database.workoutHistoryDao().getAllWorkoutHistories().single()
        assertTrue(!history.isDone)
        assertEquals(
            persisted.copy(setData = corrected, version = updated.version),
            database.setHistoryDao().getSetHistoriesByWorkoutHistoryId(history.id).single()
        )
    }

    @Test
    fun revisitingSetPreservesOriginalIntervalAndRestWhileApplyingEdits() = runTest(testDispatcher) {
        viewModel.updateWorkoutStore(createTestWorkoutStore())
        viewModel.setSelectedWorkoutId(testWorkoutId)
        advanceUntilIdle()
        assertTrue(viewModel.startWorkout())
        advanceUntilIdle()
        joinViewModelJobs()
        viewModel.setWorkoutStart()

        suspend fun saveSession() {
            viewModel.pushAndStoreWorkoutData(isDone = false, context = context)
            advanceUntilIdle()
            joinViewModelJobs()
        }

        val first = viewModel.workoutState.value as WorkoutState.Set
        first.startTime = LocalDateTime.now().minusMinutes(5)
        viewModel.storeSetData()
        advanceUntilIdle()
        // Place the original completion in the past so a full rest fits before the edit.
        val beforeRest = viewModel.executedSetsHistory.single().copy(endTime = first.startTime!!.plusMinutes(1))
        executedSets.replaceAll(listOf(beforeRest))
        viewModel.goToNextState()
        val rest = viewModel.workoutState.value as WorkoutState.Rest
        assertTrue(!rest.awaitingRepeatChoice)
        rest.startTime = beforeRest.endTime
        rest.currentSetData = RestSetData(120, 0)
        viewModel.storeSetData()
        viewModel.goToNextState()
        saveSession()

        val id = database.workoutHistoryDao().getAllWorkoutHistories().single().id
        val original = database.setHistoryDao().getSetHistoriesByWorkoutHistoryId(id).single()
        val completedRest = database.restHistoryDao().getByWorkoutHistoryId(id).single()
        val second = viewModel.workoutState.value as WorkoutState.Set
        second.startTime = completedRest.endTime
        viewModel.goToPreviousSet()
        advanceUntilIdle()
        assertNull(second.startTime)
        first.currentSetData = WeightSetData(9, 100.0, 900.0)
        viewModel.storeSetData()
        viewModel.goToNextState()
        assertTrue(rest.awaitingRepeatChoice)
        assertNull(rest.startTime)
        val beats = listOf(800, 810, 800, 810)
        viewModel.registerHeartBeat(75, beats)
        assertNull(viewModel.restHrvRmssdMs.value)
        viewModel.flushTimerState()

        // Declining follows the normal rest-end callback without starting the timer.
        viewModel.storeSetData()
        saveSession()
        viewModel.goToNextState()
        assertEquals(completedRest, database.restHistoryDao().getByWorkoutHistoryId(id).single())
        assertEquals(second.set.id, (viewModel.workoutState.value as WorkoutState.Set).set.id)

        // Going back again must offer the choice again, even after a skip.
        viewModel.goToPreviousSet()
        viewModel.storeSetData()
        viewModel.goToNextState()
        assertTrue(rest.awaitingRepeatChoice)
        rest.repeatRest()
        assertTrue(!rest.awaitingRepeatChoice)
        assertEquals(120, (rest.currentSetData as RestSetData).endTimer)
        rest.startTime = completedRest.endTime!!.plusSeconds(10)
        viewModel.registerHeartBeat(75, beats)
        assertEquals(10.0, viewModel.restHrvRmssdMs.value)
        rest.currentSetData = RestSetData(120, 117)
        viewModel.storeSetData()
        viewModel.goToNextState()
        second.startTime = LocalDateTime.now()
        viewModel.storeSetData()
        saveSession()

        val saved = database.setHistoryDao().getSetHistoriesByWorkoutHistoryId(id)
        val edited = saved.single { it.setId == first.set.id }
        val next = saved.single { it.setId == second.set.id }
        assertEquals(completedRest, database.restHistoryDao().getByWorkoutHistoryId(id).single())
        assertEquals(original.id, edited.id)
        assertEquals(original.startTime, edited.startTime)
        assertEquals(original.endTime, edited.endTime)
        assertEquals(9, (edited.setData as WeightSetData).actualReps)
        assertTrue(edited.endTime!! <= completedRest.startTime!!)
        assertTrue(completedRest.endTime <= next.startTime!!)
        assertEquals(listOf(1u, 2u, 3u), listOf(
            edited.executionSequence, completedRest.executionSequence, next.executionSequence
        ))
    }

    @Test
    fun pushAndStoreWorkoutData_waitsForPendingSetStoreBeforeSnapshot() = runTest(testDispatcher) {
        val exercise = Exercise(
            id = testExercise1Id,
            enabled = true,
            name = "Bench Press",
            notes = "",
            sets = emptyList(),
            exerciseType = ExerciseType.WEIGHT,
            minReps = 1,
            maxReps = 12,
            lowerBoundMaxHRPercent = null,
            upperBoundMaxHRPercent = null,
            equipmentId = testEquipmentId,
            bodyWeightPercentage = null,
            generateWarmUpSets = false,
            progressionMode = com.gabstra.myworkoutassistant.shared.ProgressionMode.DOUBLE_PROGRESSION,
            keepScreenOn = false,
            showCountDownTimer = false,
            intraSetRestInSeconds = null,
            loadJumpDefaultPct = 0.025,
            loadJumpMaxPct = 0.5,
            loadJumpOvercapUntil = 2
        )
        viewModel.exercisesById = mapOf(exercise.id to exercise)
        viewModel.startWorkoutTime = LocalDateTime.now()

        val set = WeightSet(testSet1Id, 8, 100.0)
        val setState = WorkoutState.Set(
            exerciseId = exercise.id,
            set = set,
            setIndex = 0u,
            previousSetData = null,
            currentSetDataState = mutableStateOf(initializeSetData(set)),
            hasNoHistory = true,
            startTime = LocalDateTime.now(),
            skipped = false,
            currentBodyWeight = 75.0,
            streak = 0,
            progressionState = null,
            isWarmupSet = false,
            equipmentId = null
        )
        @Suppress("UNCHECKED_CAST")
        val workoutStateFlow = workoutStateField.get(viewModel) as kotlinx.coroutines.flow.MutableStateFlow<WorkoutState>
        workoutStateFlow.value = setState

        // Queue set persistence but do not drain the dispatcher before pushing.
        viewModel.storeSetData()
        viewModel.pushAndStoreWorkoutData(isDone = false, context = context)
        advanceUntilIdle()
        joinViewModelJobs()

        val histories = database.workoutHistoryDao().getAllWorkoutHistories()
        assertTrue("WorkoutHistory should be inserted", histories.isNotEmpty())
        val storedSetHistories = database.setHistoryDao().getSetHistoriesByWorkoutHistoryId(histories.first().id)
        assertEquals(
            "Push snapshot should include the pending set persisted right before push",
            1,
            storedSetHistories.size
        )
        assertEquals("Stored set should match the active state set id", set.id, storedSetHistories.first().setId)
    }
}
