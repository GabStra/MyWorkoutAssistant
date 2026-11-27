package com.gabstra.myworkoutassistant.shared.viewmodels

import android.content.Context
import androidx.lifecycle.viewModelScope
import androidx.room.Room
import androidx.test.core.app.ApplicationProvider
import com.gabstra.myworkoutassistant.shared.AppDatabase
import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.Workout
import com.gabstra.myworkoutassistant.shared.WorkoutHistory
import com.gabstra.myworkoutassistant.shared.WorkoutStore
import com.gabstra.myworkoutassistant.shared.WorkoutStoreRepository
import com.gabstra.myworkoutassistant.shared.coroutines.TestDispatcherProvider
import com.gabstra.myworkoutassistant.shared.equipments.Barbell
import com.gabstra.myworkoutassistant.shared.equipments.Plate
import com.gabstra.myworkoutassistant.shared.sets.WeightSet
import com.gabstra.myworkoutassistant.shared.workout.completion.CompletionPushState
import com.gabstra.myworkoutassistant.shared.workout.completion.CompletionPushTracker
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.Job
import kotlinx.coroutines.joinAll
import kotlinx.coroutines.test.StandardTestDispatcher
import kotlinx.coroutines.test.TestDispatcher
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.advanceUntilIdle
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.runTest
import kotlinx.coroutines.test.setMain
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import java.io.File
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.LocalTime
import java.util.UUID

/**
 * Focused regression for session identity hand-off on resume.
 *
 * Completing workout X leaves [CompletionPushTracker] in Running/Succeeded with X's session
 * start and history id. A later successful resume of Y must reset that identity; otherwise an
 * in-flight active attempt can block Y's final save, and a succeeded attempt can make Y reuse
 * X's pending history id.
 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [30])
@OptIn(ExperimentalCoroutinesApi::class)
class WorkoutViewModelResumeCompletionResetTest {

    private lateinit var database: AppDatabase
    private lateinit var viewModel: WorkoutViewModel
    private lateinit var context: Context
    private lateinit var workoutStoreRepository: WorkoutStoreRepository
    private lateinit var testDispatcher: TestDispatcher
    private lateinit var completionPushTracker: CompletionPushTracker

    private val workoutId = UUID.randomUUID()
    private val workoutGlobalId = UUID.randomUUID()
    private val exerciseId = UUID.randomUUID()
    private val equipmentId = UUID.randomUUID()

    @Before
    fun setup() {
        testDispatcher = StandardTestDispatcher()
        Dispatchers.setMain(testDispatcher)
        context = ApplicationProvider.getApplicationContext()

        database = Room.inMemoryDatabaseBuilder(context, AppDatabase::class.java)
            .allowMainThreadQueries()
            .build()

        val tempDir = File(context.cacheDir, "resume_completion_reset_store")
        tempDir.mkdirs()
        workoutStoreRepository = WorkoutStoreRepository(tempDir)

        viewModel = WorkoutViewModel(TestDispatcherProvider(testDispatcher))
        inject("setHistoryDao", database.setHistoryDao())
        inject("restHistoryDao", database.restHistoryDao())
        inject("workoutHistoryDao", database.workoutHistoryDao())
        inject("workoutScheduleDao", database.workoutScheduleDao())
        inject("workoutRecordDao", database.workoutRecordDao())
        inject("exerciseInfoDao", database.exerciseInfoDao())
        inject("exerciseSessionProgressionDao", database.exerciseSessionProgressionDao())
        viewModel.initWorkoutStoreRepository(workoutStoreRepository)

        val trackerField = WorkoutViewModel::class.java.getDeclaredField("completionPushTracker")
        trackerField.isAccessible = true
        completionPushTracker = trackerField.get(viewModel) as CompletionPushTracker
    }

    @After
    fun tearDown() {
        viewModel.workoutTimerService.unregisterAll()
        Dispatchers.resetMain()
        database.close()
    }

    @Test
    fun successfulResume_clearsStaleRunningAttemptAndAllowsNewCompletion() = runTest(testDispatcher) {
        prepareResumeFixture()
        val stale = completionPushTracker.register(
            sessionStart = LocalDateTime.now().minusHours(1),
        )
        assertNotNull(stale)
        assertTrue(completionPushStateIsRunning())

        resumeSuccessfully()

        assertTrue(
            "A new session must not inherit the previous session's Running attempt",
            viewModel.completionPushState.value is CompletionPushState.Idle
        )
        assertNotNull(
            "The resumed session must be able to register its own completion push",
            completionPushTracker.register(sessionStart = LocalDateTime.now())
        )
    }

    @Test
    fun successfulResume_clearsStaleSucceededHistoryIdentity() = runTest(testDispatcher) {
        prepareResumeFixture()
        val stale = completionPushTracker.register(
            sessionStart = LocalDateTime.now().minusHours(1),
        )
        assertNotNull(stale)
        val staleHistoryId = UUID.randomUUID()
        assertNotNull(completionPushTracker.succeed(stale!!, staleHistoryId))
        assertTrue(viewModel.completionPushState.value is CompletionPushState.Succeeded)

        resumeSuccessfully()

        assertTrue(
            "A new session must not inherit the previous session's Succeeded identity",
            viewModel.completionPushState.value is CompletionPushState.Idle
        )
        val fresh = completionPushTracker.register(sessionStart = LocalDateTime.now())
        assertNotNull(fresh)
        assertNotEquals(
            "The resumed session must not reuse the previous session's pending history id",
            staleHistoryId,
            fresh!!.historyId
        )
    }

    private fun completionPushStateIsRunning(): Boolean =
        viewModel.completionPushState.value is CompletionPushState.Running

    private suspend fun TestScope.resumeSuccessfully() {
        var successes = 0
        var rejections = 0
        viewModel.resumeWorkoutFromRecord(
            onEnd = { successes++ },
            onRejected = { rejections++ },
        )
        // Resume performs Room suspend DAO calls on the query executor, so draining the test
        // scheduler alone does not finish it. Await the ViewModel job before asserting its result.
        advanceUntilIdle()
        viewModel.viewModelScope.coroutineContext[Job]?.children?.toList()?.joinAll()
        advanceUntilIdle()
        assertEquals(1, successes)
        val stateMachineField = WorkoutViewModel::class.java.getDeclaredField("stateMachine")
        stateMachineField.isAccessible = true
        assertNotNull("A successful resume must build and activate its state machine", stateMachineField.get(viewModel))
        assertEquals(0, rejections)
    }

    private suspend fun TestScope.prepareResumeFixture() {
        val workout = workout()
        val workoutStore = WorkoutStore(
            workouts = listOf(workout),
            equipments = listOf(barbell()),
            birthDateYear = 1990,
            weightKg = 75.0,
            progressionPercentageAmount = 0.0,
        )
        workoutStoreRepository.saveWorkoutStore(workoutStore)
        viewModel.updateWorkoutStore(workoutStore)
        viewModel.setSelectedWorkoutId(workoutId)
        advanceUntilIdle()

        val historyId = UUID.randomUUID()
        val startTime = LocalDateTime.now().minusMinutes(5)
        database.workoutHistoryDao().insert(
            WorkoutHistory(
                id = historyId,
                workoutId = workoutId,
                date = startTime.toLocalDate(),
                time = LocalTime.NOON,
                startTime = startTime,
                duration = 120,
                heartBeatRecords = emptyList(),
                isDone = false,
                hasBeenSentToHealth = false,
                globalId = workoutGlobalId,
                version = 1u,
            )
        )
        viewModel.prepareResumeWorkout(workoutId, historyId)
        advanceUntilIdle()
    }

    private fun workout(): Workout = Workout(
        id = workoutId,
        name = "Resume completion reset",
        description = "",
        workoutComponents = listOf(exercise()),
        order = 0,
        creationDate = LocalDate.now(),
        globalId = workoutGlobalId,
        type = 0,
    )

    private fun exercise(): Exercise = Exercise(
        id = exerciseId,
        enabled = true,
        name = "Executable",
        notes = "",
        sets = listOf(WeightSet(UUID.randomUUID(), reps = 8, weight = 80.0)),
        exerciseType = ExerciseType.WEIGHT,
        minReps = 5,
        maxReps = 12,
        lowerBoundMaxHRPercent = null,
        upperBoundMaxHRPercent = null,
        equipmentId = equipmentId,
        bodyWeightPercentage = null,
        generateWarmUpSets = false,
        progressionMode = com.gabstra.myworkoutassistant.shared.ProgressionMode.DOUBLE_PROGRESSION,
        keepScreenOn = false,
        showCountDownTimer = false,
        intraSetRestInSeconds = null,
        loadJumpDefaultPct = 0.025,
        loadJumpMaxPct = 0.5,
        loadJumpOvercapUntil = 2,
    )

    private fun barbell(): Barbell = Barbell(
        id = equipmentId,
        name = "Test Barbell",
        availablePlates = listOf(
            Plate(20.0, 20.0),
            Plate(10.0, 15.0),
            Plate(5.0, 10.0),
            Plate(2.5, 5.0),
            Plate(1.25, 3.0),
        ),
        sleeveLength = 200,
        barWeight = 20.0,
    )

    private fun inject(name: String, value: Any) {
        val field = WorkoutViewModel::class.java.getDeclaredField(name)
        field.isAccessible = true
        field.set(viewModel, value)
    }
}
