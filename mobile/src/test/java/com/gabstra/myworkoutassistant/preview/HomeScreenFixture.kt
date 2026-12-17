package com.gabstra.myworkoutassistant.preview

import android.app.Application
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.remember
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.tooling.preview.Preview
import androidx.room.Room
import androidx.test.core.app.ApplicationProvider
import com.gabstra.myworkoutassistant.AppViewModel
import com.gabstra.myworkoutassistant.composables.ConnectedWatchesDialog
import com.gabstra.myworkoutassistant.composables.ProfilePickerDialog
import com.gabstra.myworkoutassistant.screens.WorkoutsScreen
import com.gabstra.myworkoutassistant.screens.WorkoutsTopBar
import com.gabstra.myworkoutassistant.shared.profile.UserProfile
import com.gabstra.myworkoutassistant.shared.AppDatabase
import com.gabstra.myworkoutassistant.shared.Workout
import com.gabstra.myworkoutassistant.shared.sets.WeightSet
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.ExerciseDefinition
import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.MuscleGroup
import com.gabstra.myworkoutassistant.shared.motion.ExerciseMovementRef
import com.gabstra.myworkoutassistant.shared.equipments.Barbell
import com.gabstra.myworkoutassistant.shared.equipments.Plate
import com.gabstra.myworkoutassistant.shared.WorkoutHistoryDao
import com.gabstra.myworkoutassistant.shared.SetHistoryDao
import com.gabstra.myworkoutassistant.shared.WorkoutScheduleDao
import com.gabstra.myworkoutassistant.shared.WorkoutSchedule
import com.gabstra.myworkoutassistant.shared.WorkoutStore
import com.gabstra.myworkoutassistant.shared.WorkoutPlan
import com.gabstra.myworkoutassistant.ui.theme.MyWorkoutAssistantTheme
import com.gabstra.myworkoutassistant.shared.export.WorkoutDataExportRange
import java.time.LocalDate
import java.util.UUID

private val previewPlanId = UUID.fromString("00000000-0000-0000-0000-000000000101")
private val previewRecurringSessionId = UUID.fromString("00000000-0000-0000-0000-000000000102")
private val previewWorkoutIds = listOf(
    UUID.fromString("00000000-0000-0000-0000-000000000201"),
    UUID.fromString("00000000-0000-0000-0000-000000000202"),
    UUID.fromString("00000000-0000-0000-0000-000000000203"),
)

private fun previewStore(): WorkoutStore {
    val workouts = listOf(
        "Upper-body strength", "Lower-body strength", "Full-body conditioning",
    ).mapIndexed { index, name ->
        Workout(
            id = previewWorkoutIds[index],
            globalId = UUID.fromString(
                "00000000-0000-0000-0000-${(301 + index).toString().padStart(12, '0')}",
            ),
            name = name,
            description = "Preview workout ${index + 1}",
            workoutComponents = emptyList(),
            order = index,
            creationDate = LocalDate.of(2026, 1, 1),
            type = 0,
            workoutPlanId = previewPlanId,
        )
    }
    return WorkoutStore(
        workouts = workouts,
        workoutPlans = listOf(WorkoutPlan(previewPlanId, "Weekly plan", workouts.map { it.id }, 0)),
        birthDateYear = 1990,
        weightKg = 75.0,
        progressionPercentageAmount = 2.5,
    )
}

@Composable
private fun HomeScreenFixture(tabIndex: Int, populatedAlarms: Boolean = false, recurring: Boolean = false, populatedLibrary: Boolean = false, populatedEquipment: Boolean = false, oneDisabled: Boolean = false, weeklyObjectives: Boolean = false, recurringList: Boolean = false) {
    val application = ApplicationProvider.getApplicationContext<Application>()
    val database = remember {
        Room.inMemoryDatabaseBuilder(application, AppDatabase::class.java)
            .allowMainThreadQueries().build()
    }
    DisposableEffect(database) { onDispose { database.close() } }
    val fixtureReady = remember(database, populatedAlarms) { mutableStateOf(false) }
    LaunchedEffect(database, populatedAlarms) {
        if (populatedAlarms) kotlinx.coroutines.runBlocking {
            database.workoutScheduleDao().insert(WorkoutSchedule(
                id = UUID.fromString("00000000-0000-0000-0000-000000000401"),
                workoutId = UUID.fromString("00000000-0000-0000-0000-000000000301"),
                label = "Morning training", hour = 7, minute = 30,
                daysOfWeek = (1 shl 1) or (1 shl 3) or (1 shl 5),
            ))
            database.workoutScheduleDao().insert(WorkoutSchedule(
                id = UUID.fromString("00000000-0000-0000-0000-000000000402"),
                workoutId = UUID.fromString("00000000-0000-0000-0000-000000000301"),
                label = "Recovery session", hour = 18, minute = 5,
                isEnabled = false, specificDate = java.time.LocalDate.of(2027, 1, 25),
            ))
        }
        fixtureReady.value = true
    }
    if (!fixtureReady.value) return
    val viewModel = remember(tabIndex) { AppViewModel(application).apply {
        initScreenData(com.gabstra.myworkoutassistant.ScreenData.Workouts(tabIndex))
        setHomeTab(tabIndex)
        val store = previewStore().let { base ->
            if (!populatedLibrary) base else base.copy(exerciseDefinitions = listOf(
                ExerciseDefinition(
                    id = UUID.fromString("00000000-0000-0000-0000-000000000501"),
                    name = "Incline dumbbell press", exerciseType = ExerciseType.WEIGHT,
                    muscleGroups = setOf(MuscleGroup.FRONT_CHEST, MuscleGroup.FRONT_DELTOIDS),
                    movementRef = ExerciseMovementRef.forWearSkeletonJson("fixture-missing", "{}"),
                ),
                ExerciseDefinition(
                    id = UUID.fromString("00000000-0000-0000-0000-000000000502"),
                    name = "Single-arm cable row", exerciseType = ExerciseType.WEIGHT,
                ),
            ))
        }
        val equipmentStore = if (populatedEquipment) store.copy(equipments = listOf(
            Barbell(UUID.fromString("00000000-0000-0000-0000-000000000503"), "Olympic barbell", listOf(Plate(20.0, 40.0), Plate(10.0, 30.0)), 400, 20.0),
        )) else store
        val objectiveStore = if (weeklyObjectives) equipmentStore.copy(workouts = equipmentStore.workouts.map { it.copy(timesCompletedInAWeek = 2) }) else equipmentStore
        val displayStore = if (oneDisabled) objectiveStore.copy(workouts = objectiveStore.workouts.mapIndexed { index, workout ->
            if (index == 0) workout.copy(enabled = false) else workout
        }) else objectiveStore
        val sessionStore = if (recurring || recurringList) displayStore.copy(
            workouts = displayStore.workouts.mapIndexed { index, workout ->
                val exercise = Exercise(
                    id = UUID.randomUUID(), enabled = true, name = "Bench press", notes = "",
                    exerciseType = ExerciseType.WEIGHT, minReps = 6, maxReps = 10,
                    lowerBoundMaxHRPercent = null, upperBoundMaxHRPercent = null,
                    equipmentId = null, bodyWeightPercentage = null,
                    sets = listOf(WeightSet(UUID.randomUUID(), reps = 8, weight = 60.0)),
                )
                workout.copy(
                    name = "Weekly strength", recurringSessionId = previewRecurringSessionId,
                    prescriptionOrdinal = index + 1, workoutComponents = listOf(exercise),
                )
            },
        ) else displayStore
        updateWorkoutStore(sessionStore, triggerSend = false)
        setSelectedWorkoutPlanId(previewPlanId)
    } }
    val healthClient = remember { previewHealthConnectClient() }

    val workouts by viewModel.workoutsFlow.collectAsState()
    val plans by viewModel.workoutPlansFlow.collectAsState()
    val selectedPlan by viewModel.effectiveSelectedWorkoutPlanIdFlow.collectAsState()
    MyWorkoutAssistantTheme {
        if (workouts.size == previewWorkoutIds.size && plans.any { it.id == previewPlanId } && selectedPlan == previewPlanId) WorkoutsScreen(
            appViewModel = viewModel,
            workoutHistoryDao = database.workoutHistoryDao(),
            setHistoryDao = database.setHistoryDao(),
            workoutScheduleDao = database.workoutScheduleDao(),
            healthConnectClient = healthClient,
            onSyncClick = {},
            onCancelSync = {},
            onBackupClick = {},
            onRestoreClick = {},
            onImportWorkoutsClick = {},
            onOpenSettingsClick = {},
            onClearAllHistories = {},
            onSyncToHealthConnectClick = {},
            onExportWorkouts = {},
            onExportWorkoutPlan = {},
            onExportWorkoutDataForLlm = { range: WorkoutDataExportRange ->
                if (System.getenv("PHONE_VERIFY_EXPORT_RANGE") == "1") {
                    check(range is WorkoutDataExportRange.Custom &&
                        range.customStartDate == LocalDate.of(2026, 12, 1) &&
                        range.customEndDate == LocalDate.of(2026, 12, 10)) {
                        "Unexpected exported date range: $range"
                    }
                }
            },
            onExportEquipment = {},
            onClearAllExerciseInfo = {},
            onViewErrorLogs = {},
            onViewSensorSessions = {},
            selectedTabIndex = tabIndex,
            focusedRecurringSessionId = if (recurring) previewRecurringSessionId else null,
        )
    }
}

@Preview(name = "Session prescriptions EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Session prescriptions IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun SessionPrescriptionsFixturePreview() = HomeScreenFixture(1, recurring = true)

@Preview(name = "Status English", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Status Italian", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun StatusTabPreview() = HomeScreenFixture(0)

@Preview(name = "Weekly objectives EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Weekly objectives IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun WeeklyObjectivesFixturePreview() = HomeScreenFixture(0, weeklyObjectives = true)

@Preview(name = "Workouts English", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Workouts Italian", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun WorkoutsTabPreview() = HomeScreenFixture(1)

@Preview(name = "One disabled workout English", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "One disabled workout Italian", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun OneDisabledWorkoutFixturePreview() = HomeScreenFixture(1, oneDisabled = true)

@Preview(name = "Library English", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Library Italian", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun LibraryTabPreview() = HomeScreenFixture(2)

@Preview(name = "Equipment English", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Equipment Italian", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun EquipmentTabPreview() = HomeScreenFixture(4)

@Preview(name = "Alarms English", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Alarms Italian", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun AlarmsTabPreview() = HomeScreenFixture(3)

@Preview(name = "Alarms populated English", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Alarms populated Italian", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun PopulatedAlarmsTabPreview() = HomeScreenFixture(3, populatedAlarms = true)

@Preview(name = "Populated library EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Populated library IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun PopulatedLibraryTabPreview() = HomeScreenFixture(2, populatedLibrary = true)

@Preview(name = "Populated equipment EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Populated equipment IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun PopulatedEquipmentTabPreview() = HomeScreenFixture(4, populatedEquipment = true)

@Preview(name = "Home with profiles and watch")
@Composable
private fun ConnectedProfileHeaderPreview() {
    MyWorkoutAssistantTheme {
        WorkoutsTopBar(
            sessionTitle = null,
            profiles = listOf(UserProfile("1", "Alessandra Rossi Bianchi"), UserProfile("2", "Marco")),
            activeProfileId = "1",
            connectedWatches = listOf("Galaxy Watch"),
            onNavigationClick = {},
            onProfileSelected = {},
            onSyncClick = {},
        )
    }
}

@Preview(name = "Recurring session in workout list")
@Composable
private fun RecurringWorkoutListPreview() = HomeScreenFixture(1, recurringList = true)

@Preview(name = "Home profile picker")
@Composable
private fun HomeDialogProfilesPreview() {
    HomeScreenFixture(1)
    MyWorkoutAssistantTheme {
        ProfilePickerDialog(
            profiles = listOf(UserProfile("1", "Alessandra Rossi Bianchi"), UserProfile("2", "Marco")),
            activeProfileId = "1",
            onDismiss = {},
            onSelect = {},
        )
    }
}

@Preview(name = "Home connected watches")
@Composable
private fun HomeDialogWatchesPreview() {
    HomeScreenFixture(1)
    MyWorkoutAssistantTheme {
        ConnectedWatchesDialog(
            watchNames = listOf("Galaxy Watch4", "Galaxy Watch7"),
            onDismiss = {},
            onSync = {},
        )
    }
}
