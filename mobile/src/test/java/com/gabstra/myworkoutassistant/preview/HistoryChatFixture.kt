package com.gabstra.myworkoutassistant.preview

import android.app.Application
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.tooling.preview.Preview
import androidx.room.Room
import com.gabstra.myworkoutassistant.AppViewModel
import com.gabstra.myworkoutassistant.screens.HistoryChatScreen
import com.gabstra.myworkoutassistant.screens.HistoryChatScreenMode
import com.gabstra.myworkoutassistant.shared.AppDatabase
import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.Workout
import com.gabstra.myworkoutassistant.shared.WorkoutHistory
import com.gabstra.myworkoutassistant.shared.WorkoutStore
import com.gabstra.myworkoutassistant.shared.sets.WeightSet
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.ui.theme.MyWorkoutAssistantTheme
import java.time.LocalDate
import java.util.UUID

private val chatFixtureWorkoutId = UUID.fromString("64444444-4444-4444-4444-444444444444")
private val chatFixtureExerciseId = UUID.fromString("61111111-1111-1111-1111-111111111111")
private val chatFixtureHistoryId = UUID.fromString("70000000-0000-0000-0000-000000000004")
private val chatFixtureSetIds = listOf(
    UUID.fromString("62222222-2222-2222-2222-222222222222"),
    UUID.fromString("63333333-3333-3333-3333-333333333333"),
    UUID.fromString("63333333-3333-3333-3333-333333333334"),
)

@Preview(name = "History chat exercise EN · S24", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Composable
private fun HistoryChatExerciseEnglishPreview() {
    HistoryChatFixture(exerciseRoute = true)
}

@Preview(name = "History chat workout session EN · S24", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Composable
private fun HistoryChatWorkoutEnglishPreview() {
    HistoryChatFixture(exerciseRoute = false)
}

@Preview(name = "History chat exercise IT · S24", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun HistoryChatExerciseItalianPreview() {
    HistoryChatFixture(exerciseRoute = true)
}

@Preview(name = "History chat workout session IT · S24", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun HistoryChatWorkoutItalianPreview() {
    HistoryChatFixture(exerciseRoute = false)
}

/**
 * Renders the production chat screen and preparation flow with isolated, deterministic Room
 * history. The fixture never submits a message, so the engine is constructed but not invoked.
 */
@Composable
private fun HistoryChatFixture(exerciseRoute: Boolean) {
    val app = LocalContext.current.applicationContext as Application
    val database = remember {
        Room.inMemoryDatabaseBuilder(app, AppDatabase::class.java)
            .allowMainThreadQueries()
            .build()
    }
    DisposableEffect(database) { onDispose { database.close() } }

    val exercise = remember {
        Exercise(
            id = chatFixtureExerciseId,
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
            sets = chatFixtureSetIds.mapIndexed { index, id ->
                WeightSet(id, reps = 8, weight = 60.0 + index * 2.5)
            },
        )
    }
    val workout = remember {
        Workout(
            id = chatFixtureWorkoutId,
            globalId = UUID.fromString("65555555-5555-5555-5555-555555555555"),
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
            updateWorkoutStore(
                WorkoutStore(
                    workouts = listOf(workout),
                    birthDateYear = 1990,
                    weightKg = 75.0,
                    progressionPercentageAmount = 2.5,
                ),
                triggerSend = false,
            )
        }
    }
    val fixtureReady = remember(database) { mutableStateOf(false) }
    LaunchedEffect(database) {
        seedHistoryFixture(database, workout, exercise, chatFixtureSetIds)
        fixtureReady.value = true
    }
    if (!fixtureReady.value) return
    val loadedWorkouts by model.workoutsFlow.collectAsState()
    if (loadedWorkouts.none { it.id == workout.id }) return
    MyWorkoutAssistantTheme {
        HistoryChatScreen(
            mode = if (exerciseRoute) {
                HistoryChatScreenMode.Exercise(workout.id, exercise.id)
            } else {
                HistoryChatScreenMode.WorkoutSession(workout.id, chatFixtureHistoryId)
            },
            appViewModel = model,
            workoutHistoryDao = database.workoutHistoryDao(),
            workoutRecordDao = database.workoutRecordDao(),
            setHistoryDao = database.setHistoryDao(),
            restHistoryDao = database.restHistoryDao(),
            exerciseSessionProgressionDao = database.exerciseSessionProgressionDao(),
            onGoBack = {},
        )
    }
}
