package com.gabstra.myworkoutassistant.preview

import android.app.Application
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.remember
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.tooling.preview.Preview
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.ui.Modifier
import androidx.lifecycle.ViewModel
import androidx.lifecycle.ViewModelProvider
import androidx.lifecycle.ViewModelStore
import androidx.lifecycle.ViewModelStoreOwner
import androidx.lifecycle.viewmodel.compose.viewModel
import com.gabstra.myworkoutassistant.AppViewModel
import com.gabstra.myworkoutassistant.HapticsHelper
import com.gabstra.myworkoutassistant.HapticsViewModel
import com.gabstra.myworkoutassistant.ScreenData
import com.gabstra.myworkoutassistant.screens.WorkoutScreen
import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.ProgressionMode
import com.gabstra.myworkoutassistant.shared.MuscleGroup
import com.gabstra.myworkoutassistant.shared.Workout
import com.gabstra.myworkoutassistant.shared.WorkoutStore
import com.gabstra.myworkoutassistant.shared.WorkoutStoreRepository
import com.gabstra.myworkoutassistant.shared.sets.WeightSet
import com.gabstra.myworkoutassistant.shared.sets.RestSet
import com.gabstra.myworkoutassistant.shared.sets.BodyWeightSet
import com.gabstra.myworkoutassistant.shared.sets.TimedDurationSet
import com.gabstra.myworkoutassistant.shared.sets.EnduranceSet
import com.gabstra.myworkoutassistant.shared.sets.RunningSet
import com.gabstra.myworkoutassistant.shared.sets.WeightedEffortSet
import com.gabstra.myworkoutassistant.shared.running.RunningPrescription
import com.gabstra.myworkoutassistant.shared.running.RunningEnvironment
import com.gabstra.myworkoutassistant.shared.running.RunningTargetType
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutState
import com.gabstra.myworkoutassistant.shared.equipments.Generic
import com.gabstra.myworkoutassistant.shared.equipments.Barbell
import com.gabstra.myworkoutassistant.shared.equipments.Plate
import com.gabstra.myworkoutassistant.shared.viewmodels.WorkoutViewModel
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Superset
import com.gabstra.myworkoutassistant.ui.theme.MyWorkoutAssistantTheme
import java.time.LocalDate
import java.util.UUID

private val fixtureWorkoutId = UUID.fromString("a1000000-0000-0000-0000-000000000001")
private val fixtureExerciseId = UUID.fromString("a1000000-0000-0000-0000-000000000002")
private val fixtureEquipmentId = UUID.fromString("babe5d97-a86d-4ec2-84b6-634034aa847c")

@Preview(name = "Active workout S24 English", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Active workout S24 Italian", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun ActiveWorkoutFixturePreview() {
    ActiveWorkoutFixture(false)
}

@Preview(name = "Workout rest S24 English", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Workout rest S24 Italian", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun ActiveWorkoutRestFixturePreview() {
    ActiveWorkoutFixture(true)
}

@Preview(name = "Workout rest dialog S24 English", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Workout rest dialog S24 Italian", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun ActiveWorkoutRestDialogFixturePreview() {
    ActiveWorkoutFixture(showRest = true, showDialog = true)
}

@Preview(name = "Active bodyweight EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Active bodyweight IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun ActiveBodyweightFixturePreview() = ActiveWorkoutFixture(false, type = ExerciseType.BODY_WEIGHT)

@Preview(name = "Active countdown EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Active countdown IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun ActiveCountdownFixturePreview() = ActiveWorkoutFixture(false, type = ExerciseType.COUNTDOWN)

@Preview(name = "Active countup EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Active countup IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun ActiveCountupFixturePreview() = ActiveWorkoutFixture(false, type = ExerciseType.COUNTUP)

@Preview(name = "Active treadmill EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Active treadmill IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun ActiveRunningFixturePreview() = ActiveWorkoutFixture(false, type = ExerciseType.RUNNING)

@Preview(name = "Active weighted effort EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Active weighted effort IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun ActiveWeightedEffortFixturePreview() = ActiveWorkoutFixture(false, type = ExerciseType.COUNTUP, weightedEffort = true)

@Preview(name = "Active barbell EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Active barbell IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun ActiveBarbellFixturePreview() = ActiveWorkoutFixture(false, barbell = true)

@Preview(name = "Barbell rest EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Barbell rest IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun BarbellRestFixturePreview() = ActiveWorkoutFixture(true, barbell = true)

@Preview(name = "Workout complete EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Workout complete IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun CompletedWorkoutFixturePreview() = ActiveWorkoutFixture(false, complete = true)

@Preview(name = "Skipped running EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Skipped running IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun SkippedRunningFixturePreview() = ActiveWorkoutFixture(false, type = ExerciseType.RUNNING, skipRunning = true)

@Preview(name = "Mixed superset EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Mixed superset IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun MixedSupersetWorkoutFixturePreview() = ActiveWorkoutFixture(false, mixedSuperset = true)

/**
 * Runs the production WorkoutScreen and starts a synthetic session through WorkoutViewModel.
 * The ViewModel's normal database initializers use Room's app-private database, which is isolated
 * by the preview renderer's Robolectric application data directory.
 */
@Composable
private fun ActiveWorkoutFixture(showRest: Boolean, showDialog: Boolean = false, type: ExerciseType = ExerciseType.WEIGHT, weightedEffort: Boolean = false, barbell: Boolean = false, complete: Boolean = false, skipRunning: Boolean = false, mixedSuperset: Boolean = false) {
    val app = LocalContext.current.applicationContext as Application
    val fixtureReady = remember(app) { mutableStateOf(false) }
    LaunchedEffect(app) {
        app.getSharedPreferences("workout_state", android.content.Context.MODE_PRIVATE)
            .edit().putBoolean("isWorkoutInProgress", true).apply()
        fixtureReady.value = true
    }
    if (!fixtureReady.value) return
    val workout = remember {
        Workout(
            id = fixtureWorkoutId,
            globalId = UUID.fromString("a1000000-0000-0000-0000-000000000003"),
            name = "Upper body strength",
            description = "Preview session",
            workoutComponents = Exercise(
                    id = fixtureExerciseId,
                    enabled = true,
                    name = "Barbell bench press",
                    notes = "Controlled eccentric",
                    muscleGroups = if (barbell) setOf(MuscleGroup.FRONT_CHEST, MuscleGroup.FRONT_TRICEPS) else null,
                    sets = listOf(
                        when (type) {
                            ExerciseType.BODY_WEIGHT -> BodyWeightSet(UUID.fromString("a1000000-0000-0000-0000-000000000004"), 8, 5.0)
                            ExerciseType.COUNTDOWN -> TimedDurationSet(UUID.fromString("a1000000-0000-0000-0000-000000000004"), 60_000, false, false)
                            ExerciseType.COUNTUP -> if (weightedEffort) WeightedEffortSet(
                                UUID.fromString("a1000000-0000-0000-0000-000000000004"),
                                timeInMillis = 600_000, targetWeight = 30.0, autoStart = false,
                            ) else EnduranceSet(UUID.fromString("a1000000-0000-0000-0000-000000000004"), 600_000, false, false)
                            ExerciseType.RUNNING -> RunningSet(UUID.fromString("a1000000-0000-0000-0000-000000000004"))
                            else -> WeightSet(UUID.fromString("a1000000-0000-0000-0000-000000000004"), 8, 60.0)
                        },
                    ) + if (type == ExerciseType.WEIGHT) listOf(
                        RestSet(UUID.fromString("a1000000-0000-0000-0000-000000000007"), 90),
                        WeightSet(UUID.fromString("a1000000-0000-0000-0000-000000000005"), 8, 60.0),
                        WeightSet(UUID.fromString("a1000000-0000-0000-0000-000000000006"), 8, 60.0),
                    ) else emptyList(),
                    exerciseType = type,
                    minReps = 6,
                    maxReps = 10,
                    lowerBoundMaxHRPercent = null,
                    upperBoundMaxHRPercent = null,
                    equipmentId = fixtureEquipmentId,
                    bodyWeightPercentage = if (type == ExerciseType.BODY_WEIGHT) 100.0 else null,
                    progressionMode = ProgressionMode.OFF,
                    runningPrescription = if (type == ExerciseType.RUNNING) RunningPrescription(
                        RunningEnvironment.TREADMILL, RunningTargetType.TIME, 1200.0,
                    ) else null,
                ).let { first ->
                    if (!mixedSuperset) listOf(first) else {
                        val second = first.copy(
                            id = UUID.fromString("a1000000-0000-0000-0000-000000000028"),
                            name = "Weighted carry",
                            exerciseType = ExerciseType.COUNTUP,
                            sets = listOf(WeightedEffortSet(UUID.fromString("a1000000-0000-0000-0000-000000000029"), timeInMillis = 600_000, targetWeight = 30.0, autoStart = false)),
                        )
                        listOf(Superset(UUID.fromString("a1000000-0000-0000-0000-000000000030"), true, listOf(first, second), emptyMap()))
                    }
                },
            order = 0,
            creationDate = LocalDate.of(2026, 12, 1),
            type = 0,
            cyclingPowerEnabled = false,
            motionCaptureEnabled = false,
        )
    }
    val store = remember(workout) {
        WorkoutStore(
            workouts = listOf(workout),
            birthDateYear = 1990,
            weightKg = 75.0,
            equipments = listOf(if (barbell) Barbell(fixtureEquipmentId, "Olympic barbell", listOf(Plate(20.0, 40.0), Plate(20.0, 40.0)), 400, 20.0) else Generic(fixtureEquipmentId, "Generic")),
            workoutPlans = emptyList(),
            progressionPercentageAmount = 0.0,
            measuredMaxHeartRate = null,
            restingHeartRate = null,
            cyclingPowerDeviceName = null,
        )
    }
    val fixtureViewModelStore = remember(workout) { ViewModelStore() }
    val fixtureViewModelStoreOwner = remember(fixtureViewModelStore) {
        object : ViewModelStoreOwner {
            override val viewModelStore: ViewModelStore = fixtureViewModelStore
        }
    }
    DisposableEffect(fixtureViewModelStore) {
        onDispose { fixtureViewModelStore.clear() }
    }
    val appModel: AppViewModel = viewModel(
        viewModelStoreOwner = fixtureViewModelStoreOwner,
        key = "active-workout-preview-app",
        factory = remember(app, store) {
            object : ViewModelProvider.Factory {
                @Suppress("UNCHECKED_CAST")
                override fun <T : ViewModel> create(modelClass: Class<T>): T {
                    return AppViewModel(app).apply {
                        updateWorkoutStore(store, triggerSend = false)
                        initScreenData(ScreenData.Workout(workout.id))
                    } as T
                }
            }
        }
    )
    val workoutModel: WorkoutViewModel = viewModel(
        viewModelStoreOwner = fixtureViewModelStoreOwner,
        key = "active-workout-preview-workout",
        factory = remember(app, store) {
            object : ViewModelProvider.Factory {
                @Suppress("UNCHECKED_CAST")
                override fun <T : ViewModel> create(modelClass: Class<T>): T {
                    return WorkoutViewModel().apply {
                        initWorkoutHistoryDao(app)
                        initWorkoutRecordDao(app)
                        initWorkoutScheduleDao(app)
                        initExerciseHistoryDao(app)
                        initRestHistoryDao(app)
                        initExerciseInfoDao(app)
                        initExerciseSessionProgressionDao(app)
                        initWorkoutStoreRepository(
                            WorkoutStoreRepository(
                                filesDir = app.cacheDir.resolve("active-workout-preview-profile"),
                                sharedFilesDir = app.cacheDir.resolve("active-workout-preview-shared"),
                            ).apply { saveWorkoutStore(store) }
                        )
                        updateWorkoutStore(store)
                        setSelectedWorkoutId(workout.id)
                    } as T
                }
            }
        }
    )
    val hapticsModel: HapticsViewModel = viewModel(
        viewModelStoreOwner = fixtureViewModelStoreOwner,
        key = "active-workout-preview-haptics",
        factory = remember(app) {
            object : ViewModelProvider.Factory {
                @Suppress("UNCHECKED_CAST")
                override fun <T : ViewModel> create(modelClass: Class<T>): T {
                    return HapticsViewModel(app, HapticsHelper(app)) as T
                }
            }
        },
    )
    LaunchedEffect(workoutModel) {
        workoutModel.startWorkout()
    }
    val screenState by workoutModel.screenState.collectAsState()
    LaunchedEffect(showRest, screenState.workoutState) {
        if (showRest && screenState.workoutState is WorkoutState.Set) workoutModel.goToNextState()
    }
    LaunchedEffect(complete, screenState.workoutState) {
        if (complete && screenState.workoutState is WorkoutState.Set) workoutModel.finishWorkoutEarly(app)
    }
    LaunchedEffect(skipRunning, screenState.workoutState) {
        if (skipRunning && screenState.workoutState is WorkoutState.Set) workoutModel.skipCurrentExercise(app)
    }
    LaunchedEffect(showDialog, screenState.workoutState) {
        if (showDialog && screenState.workoutState is WorkoutState.Rest) workoutModel.openCustomDialog()
    }
    MyWorkoutAssistantTheme {
        Surface(modifier = Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) {
        WorkoutScreen(
            appViewModel = appModel,
            workoutViewModel = workoutModel,
            hapticsViewModel = hapticsModel,
        )
        }
    }
}
