package com.gabstra.myworkoutassistant.preview

import android.app.Application
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.remember
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.tooling.preview.Preview
import androidx.room.Room
import com.gabstra.myworkoutassistant.AppViewModel
import com.gabstra.myworkoutassistant.screens.ExerciseDetailScreen
import com.gabstra.myworkoutassistant.shared.AppDatabase
import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.SetHistory
import com.gabstra.myworkoutassistant.shared.Workout
import com.gabstra.myworkoutassistant.shared.WorkoutStore
import com.gabstra.myworkoutassistant.shared.WorkoutHistory
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import com.gabstra.myworkoutassistant.shared.sets.WeightSet
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.ui.theme.MyWorkoutAssistantTheme
import java.time.LocalDate
import java.util.UUID

private val historyWorkoutId = UUID.fromString("64444444-4444-4444-4444-444444444444")
private val historyExerciseId = UUID.fromString("61111111-1111-1111-1111-111111111111")
private val historyWorkoutGlobalId = UUID.fromString("65555555-5555-5555-5555-555555555555")
private val historySetIds = listOf(
    UUID.fromString("62222222-2222-2222-2222-222222222222"),
    UUID.fromString("63333333-3333-3333-3333-333333333333"),
    UUID.fromString("63333333-3333-3333-3333-333333333334"),
)

@Preview(name = "Exercise history populated EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Exercise history populated IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun PopulatedExerciseHistoryPreview() {
    PopulatedExerciseHistoryFixture(2)
}

@Preview(name = "Exercise charts populated EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Exercise charts populated IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun PopulatedExerciseChartsPreview() {
    PopulatedExerciseHistoryFixture(1)
}

/**
 * Exercises the real history composable using persisted deterministic DAO data rather than
 * preview-only UI. The database is local to this fixture and is closed with its composition.
 */
@Composable
private fun PopulatedExerciseHistoryFixture(tab: Int) {
    val app = LocalContext.current.applicationContext as Application
    val database = remember {
        Room.inMemoryDatabaseBuilder(app, AppDatabase::class.java)
            .allowMainThreadQueries()
            .build()
    }
    DisposableEffect(database) { onDispose { database.close() } }

    val exercise = remember {
        Exercise(
            id = historyExerciseId,
            enabled = true,
            name = "Barbell bench press",
            notes = "Controlled tempo",
            exerciseType = ExerciseType.WEIGHT,
            minReps = 6,
            maxReps = 10,
            lowerBoundMaxHRPercent = null,
            upperBoundMaxHRPercent = null,
            equipmentId = null,
            bodyWeightPercentage = null,
            sets = historySetIds.mapIndexed { index, id ->
                WeightSet(id, reps = 8, weight = 60.0 + index * 2.5)
            },
        )
    }
    val workout = remember {
        Workout(
            id = historyWorkoutId,
            globalId = historyWorkoutGlobalId,
            name = "Upper body strength",
            description = "Progressive bench press training",
            workoutComponents = listOf(exercise),
            order = 0,
            creationDate = LocalDate.of(2026, 1, 1),
            type = 0,
        )
    }

    val model = remember(workout.id) {
        AppViewModel(app).apply {
            updateWorkoutStore(WorkoutStore(workouts = listOf(workout), birthDateYear = 1990,
                weightKg = 75.0, progressionPercentageAmount = 2.5), triggerSend = false)
        }
    }
    val fixtureReady = remember(database) { mutableStateOf(false) }
    LaunchedEffect(database) {
        seedHistoryFixture(database, workout, exercise, historySetIds)
        fixtureReady.value = true
    }
    if (!fixtureReady.value) return

    val loadedWorkouts by model.workoutsFlow.collectAsState()
    if (loadedWorkouts.none { it.id == workout.id }) return
    MyWorkoutAssistantTheme {
        ExerciseDetailScreen(
            appViewModel = model,
            workout = workout,
            workoutHistoryDao = database.workoutHistoryDao(),
            setHistoryDao = database.setHistoryDao(),
            restHistoryDao = database.restHistoryDao(),
            exercise = exercise,
            initialSelectedTabIndex = tab,
            onGoBack = {},
        )
    }
}

internal fun seedHistoryFixture(database: AppDatabase, workout: Workout, exercise: Exercise, setIds: List<UUID>, imported: Boolean = false, cycling: Boolean = false, singlePowerReading: Boolean = false, running: Boolean = false, runningWithoutRoute: Boolean = false) {
    kotlinx.coroutines.runBlocking {
        val workoutHistoryDao = database.workoutHistoryDao()
        val setHistoryDao = database.setHistoryDao()
        val dates = listOf(
            LocalDate.of(2026, 10, 20),
            LocalDate.of(2026, 11, 3),
            LocalDate.of(2026, 11, 17),
            LocalDate.of(2026, 12, 1),
        )
        val histories = dates.mapIndexed { sessionIndex, date ->
            val id = UUID.fromString(
                "70000000-0000-0000-0000-%012d".format(sessionIndex + 1)
            )
            val start = date.atTime(17, 30)
            WorkoutHistory(
                id = id,
                workoutId = workout.id,
                date = date,
                time = start.toLocalTime(),
                startTime = start,
                duration = 2700 + sessionIndex * 90,
                heartBeatRecords = listOf(92, 108, 124, 137, 129, 116),
                runningResults = if (running) listOf(com.gabstra.myworkoutassistant.shared.running.RunningResult(
                    exerciseId = "a1000000-0000-0000-0000-000000000099", elapsedTimeMillis = 1_847_000,
                    distanceMeters = 4_320.0, averagePaceSecondsPerKilometer = 427.5,
                    averageHeartRateBpm = 148, minHeartRateBpm = 112, maxHeartRateBpm = 171,
                    route = if (runningWithoutRoute) emptyList() else listOf(
                        com.gabstra.myworkoutassistant.shared.running.RunningRoutePoint(41.9028, 12.4964, 0),
                        com.gabstra.myworkoutassistant.shared.running.RunningRoutePoint(41.9033, 12.4972, 40_000),
                        com.gabstra.myworkoutassistant.shared.running.RunningRoutePoint(41.9045, 12.4976, 150_000),
                    ),
                )) else emptyList(),
                cyclingPowerSamples = if (cycling) listOf(140, 180, 220, 195).take(if (singlePowerReading) 1 else 4).mapIndexed { index, watts ->
                    com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerHistorySample(
                        epochTimeMs = 1_800_000_000_000L + index * 10_000L, watts = watts,
                        cadenceRpm = null, leftBalancePercent = null,
                    )
                } else emptyList(),
                isDone = true,
                origin = if (imported) com.gabstra.myworkoutassistant.shared.WorkoutHistoryOrigin.USER_IMPORTED else com.gabstra.myworkoutassistant.shared.WorkoutHistoryOrigin.RECORDED,
                startTimeKnown = !imported,
                hasBeenSentToHealth = false,
                globalId = UUID.fromString(
                    "71000000-0000-0000-0000-%012d".format(sessionIndex + 1)
                ),
            )
        }
        workoutHistoryDao.insertAll(*histories.toTypedArray())
        val loadsBySession = listOf(
            listOf(50.0, 55.0, 55.0),
            listOf(55.0, 60.0, 60.0),
            listOf(57.5, 62.5, 62.5),
            listOf(60.0, 65.0, 65.0),
        )
        histories.forEachIndexed { sessionIndex, history ->
            val start = history.startTime
            val records = loadsBySession[sessionIndex].mapIndexed { setIndex, load ->
                SetHistory(
                    id = UUID.fromString(
                        "%08d-0000-0000-0000-%012d".format(
                            72000000 + sessionIndex,
                            setIndex + 1,
                        )
                    ),
                    workoutHistoryId = history.id,
                    exerciseId = exercise.id,
                    setId = setIds[setIndex],
                    order = setIndex.toUInt(),
                    startTime = start.plusMinutes(setIndex * 2L),
                    endTime = start.plusMinutes(setIndex * 2L).plusSeconds(45),
                    setData = WeightSetData(
                        actualReps = 8 - (setIndex % 2),
                        actualWeight = load,
                        volume = load * (8 - (setIndex % 2)),
                    ),
                    skipped = false,
                    executionSequence = setIndex.toUInt(),
                    exerciseNameSnapshot = exercise.name,
                    exerciseTypeSnapshot = ExerciseType.WEIGHT.name,
                )
            }
            setHistoryDao.insertAll(*records.toTypedArray())
        }
    }
}
