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
import com.gabstra.myworkoutassistant.screens.WorkoutDetailScreen
import com.gabstra.myworkoutassistant.shared.AppDatabase
import com.gabstra.myworkoutassistant.shared.Workout
import com.gabstra.myworkoutassistant.shared.WorkoutStore
import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.ProgressionMode
import com.gabstra.myworkoutassistant.shared.sets.WeightSet
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.viewmodels.WorkoutViewModel
import com.gabstra.myworkoutassistant.ui.theme.MyWorkoutAssistantTheme
import java.time.LocalDate
import java.util.UUID

@Preview(name = "Workout overview EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Workout overview IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun WorkoutDetailFixturePreview() { WorkoutDetailFixture(0) }

@Preview(name = "Inactive exercise EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Inactive exercise IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun InactiveExerciseFixturePreview() { WorkoutDetailFixture(0, inactiveExercise = true) }

@Preview(name = "Workout charts EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Workout charts IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun WorkoutChartsFixturePreview() { WorkoutDetailFixture(1) }

@Preview(name = "Workout history EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Workout history IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun WorkoutHistoryFixturePreview() { WorkoutDetailFixture(2) }

@Preview(name = "Cycling history EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Cycling history IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun CyclingHistoryFixturePreview() { WorkoutDetailFixture(2, cycling = true) }

@Preview(name = "Single power reading EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Single power reading IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun SinglePowerReadingFixturePreview() { WorkoutDetailFixture(2, cycling = true, singlePowerReading = true) }

@Preview(name = "Running history EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Running history IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun RunningHistoryFixturePreview() { WorkoutDetailFixture(2, running = true) }

@Preview(name = "Running history no GPS EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Running history no GPS IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun RunningHistoryNoRouteFixturePreview() { WorkoutDetailFixture(2, running = true, runningWithoutRoute = true, miles = true) }

@Composable
private fun WorkoutDetailFixture(tab: Int, imported: Boolean = false, inactiveExercise: Boolean = false, cycling: Boolean = false, singlePowerReading: Boolean = false, running: Boolean = false, runningWithoutRoute: Boolean = false, miles: Boolean = false) {
    val app = LocalContext.current.applicationContext as Application
    val db = remember { Room.inMemoryDatabaseBuilder(app, AppDatabase::class.java).allowMainThreadQueries().build() }
    DisposableEffect(db) { onDispose { db.close() } }
    val workout = remember {
        val exerciseId = UUID.fromString("66666666-6666-6666-6666-666666666666")
        val exercise = Exercise(
            id = exerciseId, enabled = !inactiveExercise, name = "Barbell bench press",
            notes = "Controlled eccentric", sets = listOf(
                WeightSet(UUID.fromString("77777777-7777-7777-7777-777777777777"), 8, 60.0),
                WeightSet(UUID.fromString("88888888-8888-8888-8888-888888888888"), 8, 60.0),
                WeightSet(UUID.fromString("99999999-9999-9999-9999-999999999999"), 8, 60.0)
            ), exerciseType = ExerciseType.WEIGHT, minReps = 6, maxReps = 10,
            lowerBoundMaxHRPercent = null, upperBoundMaxHRPercent = null,
            equipmentId = null, bodyWeightPercentage = null,
            progressionMode = ProgressionMode.OFF
        )
        Workout(id = UUID.fromString("44444444-4444-4444-4444-444444444444"),
            globalId = UUID.fromString("55555555-5555-5555-5555-555555555555"),
            name = "Upper body strength", description = "Controlled strength training",
            workoutComponents = listOf(exercise), order = 0,
            creationDate = LocalDate.of(2026, 1, 1), type = 0)
    }
    val fixtureReady = remember(db, workout) { mutableStateOf(false) }
    LaunchedEffect(db, workout) {
        val exercise = workout.workoutComponents.filterIsInstance<Exercise>().single()
        seedHistoryFixture(db, workout, exercise, exercise.sets.filterIsInstance<WeightSet>().map { it.id }, imported, cycling, singlePowerReading, running, runningWithoutRoute)
        fixtureReady.value = true
    }
    if (!fixtureReady.value) return
    val fixtureStore = remember(workout) {
        WorkoutStore(workouts = listOf(workout), birthDateYear = 1990,
            weightKg = 75.0, progressionPercentageAmount = 2.5,
            distanceUnit = if (miles) com.gabstra.myworkoutassistant.shared.running.DistanceUnit.MILES else com.gabstra.myworkoutassistant.shared.running.DistanceUnit.KILOMETERS)
    }
    val appModel = remember(workout.id) {
        AppViewModel(app).apply { updateWorkoutStore(fixtureStore, triggerSend = false) }
    }
    val fixtureWorkouts by appModel.workoutsFlow.collectAsState()
    val workoutModel = remember(workout.id) {
        WorkoutViewModel().apply {
            initWorkoutHistoryDao(app)
            initWorkoutRecordDao(app)
            initWorkoutScheduleDao(app)
            initExerciseHistoryDao(app)
            initRestHistoryDao(app)
            initExerciseInfoDao(app)
            initExerciseSessionProgressionDao(app)
            updateWorkoutStore(WorkoutStore(
                workouts = listOf(workout), birthDateYear = 0, weightKg = 0.0,
                equipments = emptyList(), workoutPlans = emptyList(),
                progressionPercentageAmount = 0.0, measuredMaxHeartRate = null,
                restingHeartRate = null
            ))
            setSelectedWorkoutId(workout.id)
        }
    }
    val healthClient = remember { previewHealthConnectClient() }
    MyWorkoutAssistantTheme {
        if (fixtureWorkouts.any { it.id == workout.id }) WorkoutDetailScreen(appViewModel = appModel, healthConnectClient = healthClient, workoutViewModel = workoutModel,
            workoutHistoryDao = db.workoutHistoryDao(), workoutRecordDao = db.workoutRecordDao(),
            setHistoryDao = db.setHistoryDao(), restHistoryDao = db.restHistoryDao(),
            exerciseSessionProgressionDao = db.exerciseSessionProgressionDao(), exerciseInfoDao = db.exerciseInfoDao(),
            workoutScheduleDao = db.workoutScheduleDao(), workout = workout, initialSelectedTabIndex = tab,
            onClearAllIncompleteSessions = {}, onGoBack = {})
    }
}

@Preview(name = "Imported workout history EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Imported workout history IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun ImportedWorkoutHistoryFixturePreview() { WorkoutDetailFixture(2, imported = true) }
