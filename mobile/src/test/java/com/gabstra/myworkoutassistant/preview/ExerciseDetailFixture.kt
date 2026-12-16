package com.gabstra.myworkoutassistant.preview

import android.app.Application
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.remember
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.tooling.preview.Preview
import androidx.room.Room
import com.gabstra.myworkoutassistant.AppViewModel
import com.gabstra.myworkoutassistant.screens.ExerciseDetailScreen
import com.gabstra.myworkoutassistant.shared.AppDatabase
import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.Workout
import com.gabstra.myworkoutassistant.shared.sets.WeightSet
import com.gabstra.myworkoutassistant.shared.sets.RunningSet
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.ui.theme.MyWorkoutAssistantTheme
import java.time.LocalDate
import java.util.UUID

internal object RunningExerciseFixtureAccess {
    var model: AppViewModel? = null
}

@Preview(name = "Exercise detail EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Exercise detail IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun ExerciseDetailFixturePreview() { ExerciseDetailFixture(0) }

@Preview(name = "Exercise charts EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Exercise charts IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun ExerciseChartsFixturePreview() { ExerciseDetailFixture(1) }

@Preview(name = "Exercise history EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Exercise history IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun ExerciseHistoryFixturePreview() { ExerciseDetailFixture(2) }

@Preview(name = "Running exercise detail EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Running exercise detail IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun RunningExerciseDetailFixturePreview() { ExerciseDetailFixture(0, running = true) }

@Preview(name = "Multiple running sets EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Multiple running sets IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun MultipleRunningSetsFixturePreview() { ExerciseDetailFixture(0, running = true, multipleRunningSets = true) }

@Composable
private fun ExerciseDetailFixture(tab: Int, running: Boolean = false, multipleRunningSets: Boolean = false) {
    val app = LocalContext.current.applicationContext as Application
    val database = remember { Room.inMemoryDatabaseBuilder(app, AppDatabase::class.java).allowMainThreadQueries().build() }
    DisposableEffect(database) { onDispose { database.close() } }
    val model = remember { AppViewModel(app) }
    if (running) RunningExerciseFixtureAccess.model = model
    val exercise = remember {
        Exercise(
            id = UUID.fromString("11111111-1111-1111-1111-111111111111"), enabled = true,
            name = if (running) "Easy run" else "Barbell bench press", notes = "Controlled tempo", exerciseType = if (running) ExerciseType.RUNNING else ExerciseType.WEIGHT,
            minReps = 6, maxReps = 10, lowerBoundMaxHRPercent = null, upperBoundMaxHRPercent = null,
            equipmentId = null, bodyWeightPercentage = null,
            sets = if (running) {
                listOf(RunningSet(UUID.fromString("22222222-2222-2222-2222-222222222222"))) +
                    if (multipleRunningSets) listOf(RunningSet(UUID.fromString("33333333-3333-3333-3333-333333333333"))) else emptyList()
            } else listOf(
                WeightSet(UUID.fromString("22222222-2222-2222-2222-222222222222"), 8, 60.0),
                WeightSet(UUID.fromString("33333333-3333-3333-3333-333333333333"), 8, 65.0),
            ),
        )
    }
    val workout = remember {
        Workout(id = UUID.fromString("44444444-4444-4444-4444-444444444444"),
            globalId = UUID.fromString("55555555-5555-5555-5555-555555555555"),
            name = "Upper body", description = "", workoutComponents = listOf(exercise),
            order = 0, creationDate = LocalDate.of(2026, 1, 1), type = 0)
    }
    MyWorkoutAssistantTheme {
        ExerciseDetailScreen(appViewModel = model, workout = workout,
            workoutHistoryDao = database.workoutHistoryDao(), setHistoryDao = database.setHistoryDao(),
            restHistoryDao = database.restHistoryDao(), exercise = exercise,
            initialSelectedTabIndex = tab, onGoBack = {})
    }
}
