package com.gabstra.myworkoutassistant.preview

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.enableEdgeToEdge
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.size
import androidx.compose.ui.unit.dp
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.remember
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.Modifier
import com.gabstra.myworkoutassistant.AppViewModel
import com.gabstra.myworkoutassistant.composables.RangeDropdown
import com.gabstra.myworkoutassistant.shared.FilterRange
import com.gabstra.myworkoutassistant.shared.motion.ExerciseMovementRef
import com.gabstra.myworkoutassistant.shared.motion.ExerciseMovementStorage
import com.gabstra.myworkoutassistant.screens.WorkoutsGearTab
import com.gabstra.myworkoutassistant.screens.WorkoutOverviewTab
import com.gabstra.myworkoutassistant.screens.ExerciseOverviewTab
import com.gabstra.myworkoutassistant.screens.ExerciseMovementAction
import com.gabstra.myworkoutassistant.screens.ExerciseMovementPreviewPage
import com.gabstra.myworkoutassistant.screens.ExerciseForm
import com.gabstra.myworkoutassistant.screens.WorkoutForm
import com.gabstra.myworkoutassistant.screens.equipments.MachineForm
import com.gabstra.myworkoutassistant.screens.equipments.PlateLoadedCableForm
import com.gabstra.myworkoutassistant.screens.equipments.CardioMachineForm
import com.gabstra.myworkoutassistant.screens.equipments.AccessoryForm
import com.gabstra.myworkoutassistant.screens.equipments.DumbbellForm
import com.gabstra.myworkoutassistant.screens.equipments.DumbbellsForm
import com.gabstra.myworkoutassistant.shared.Workout
import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.ProgressionMode
import com.gabstra.myworkoutassistant.shared.sets.WeightSet
import com.gabstra.myworkoutassistant.shared.sets.RunningSet
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.equipments.Barbell
import com.gabstra.myworkoutassistant.shared.equipments.Plate
import com.gabstra.myworkoutassistant.shared.equipments.PlateLoadedCable
import com.gabstra.myworkoutassistant.shared.equipments.CardioMachine
import com.gabstra.myworkoutassistant.shared.equipments.AccessoryEquipment
import com.gabstra.myworkoutassistant.shared.equipments.Dumbbell
import com.gabstra.myworkoutassistant.shared.equipments.Dumbbells
import com.gabstra.myworkoutassistant.shared.equipments.BaseWeight
import com.gabstra.myworkoutassistant.ui.theme.MyWorkoutAssistantTheme
import java.util.UUID
import java.time.LocalDate

/** Debug-only host for checking popup windows on an Android device. */
class PhonePopupPreviewActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        setContent {
            val model = remember { AppViewModel(application) }
            val barbell = remember {
                Barbell(UUID.fromString("00000000-0000-0000-0000-000000000503"), "Olympic barbell",
                    listOf(Plate(20.0, 40.0), Plate(10.0, 30.0)), 400, 20.0)
            }
            val set = remember { WeightSet(UUID.fromString("a1000000-0000-0000-0000-000000000003"), 8, 60.0) }
            val exercise = remember {
                Exercise(id = UUID.fromString("a1000000-0000-0000-0000-000000000004"),
                    enabled = true, name = "Bench press", notes = "", sets = listOf(set),
                    exerciseType = ExerciseType.WEIGHT, minReps = 6, maxReps = 10,
                    lowerBoundMaxHRPercent = null, upperBoundMaxHRPercent = null,
                    equipmentId = null, bodyWeightPercentage = null, progressionMode = ProgressionMode.OFF)
            }

            MyWorkoutAssistantTheme {
                if (intent.getStringExtra("fixture") in setOf("exercise-form", "exercise-form-bodyweight")) {
                    val formExercise = if (intent.getStringExtra("fixture") == "exercise-form-bodyweight") {
                        exercise.copy(exerciseType = ExerciseType.BODY_WEIGHT, bodyWeightPercentage = 75.0, equipmentId = model.GENERIC_ID)
                    } else exercise
                    ExerciseForm(viewModel = model, exercise = formExercise, onExerciseUpsert = { _, _ -> }, onCancel = {})
                } else if (intent.getStringExtra("fixture") == "workout-form") {
                    val workout = remember {
                        Workout(id = UUID.fromString("a1000000-0000-0000-0000-000000000001"),
                            globalId = UUID.fromString("a1000000-0000-0000-0000-000000000002"),
                            name = "Preview workout", description = "",
                            workoutComponents = emptyList(), order = 0, creationDate = LocalDate.of(2026, 1, 1), type = 0)
                    }
                    WorkoutForm(workout = workout, onWorkoutUpsert = { _, _ -> }, onCancel = {})
                } else if (intent.getStringExtra("fixture") == "machine-form") {
                    MachineForm(onUpsert = {}, onCancel = {})
                } else if (intent.getStringExtra("fixture") == "edit-cardio") {
                    val equipment = remember { CardioMachine(UUID.fromString("a1000000-0000-0000-0000-000000000037"), "Treadmill") }
                    CardioMachineForm(cardioMachine = equipment, onUpsert = {}, onCancel = {})
                } else if (intent.getStringExtra("fixture") == "edit-accessory") {
                    val equipment = remember { AccessoryEquipment(UUID.fromString("a1000000-0000-0000-0000-000000000038"), "Lifting straps") }
                    AccessoryForm(accessory = equipment, onUpsert = {}, onCancel = {})
                } else if (intent.getStringExtra("fixture") in setOf("edit-dumbbell", "edit-dumbbells")) {
                    val weights = remember { listOf(BaseWeight(5.0), BaseWeight(10.0)) }
                    val extras = remember { listOf(BaseWeight(1.25)) }
                    if (intent.getStringExtra("fixture") == "edit-dumbbell") {
                        val equipment = remember { Dumbbell(UUID.fromString("a1000000-0000-0000-0000-000000000033"), "Adjustable dumbbell", weights, extras, 2) }
                        DumbbellForm(dumbbell = equipment, onUpsert = {}, onCancel = {})
                    } else {
                        val equipment = remember { Dumbbells(UUID.fromString("a1000000-0000-0000-0000-000000000034"), "Dumbbell pair", weights, extras, 2) }
                        DumbbellsForm(dumbbells = equipment, onUpsert = {}, onCancel = {})
                    }
                } else if (intent.getStringExtra("fixture") == "plate-cable-form") {
                    val cable = remember { PlateLoadedCable(UUID.fromString("a1000000-0000-0000-0000-000000000036"), "Plate-loaded cable", listOf(Plate(10.0, 30.0), Plate(5.0, 20.0)), 300) }
                    PlateLoadedCableForm(plateLoadedCable = cable, onUpsert = {}, onCancel = {})
                } else {
                Surface(modifier = Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) {
                    Column(modifier = Modifier.statusBarsPadding()) {
                        Text("My Workout Assistant", style = MaterialTheme.typography.headlineMedium)
                        if (intent.getStringExtra("fixture") in setOf("movement", "movement-inline")) {
                            val movementExercise = remember {
                                val json = assets.open("preview/movement-layout-fixture.json").bufferedReader().use { it.readText() }
                                val ref = ExerciseMovementRef.forWearSkeletonJson("preview-layout", json)
                                ExerciseMovementStorage.writeMovementJson(applicationContext, ref, json)
                                exercise.copy(movementRef = ref)
                            }
                            if (intent.getStringExtra("fixture") == "movement-inline") {
                                ExerciseMovementPreviewPage(movementRef = movementExercise.movementRef, modifier = Modifier.size(280.dp))
                            } else {
                                ExerciseMovementAction(movementExercise)
                            }
                        } else if (intent.getStringExtra("fixture") == "range") {
                            val range = remember { mutableStateOf(FilterRange.ALL) }
                            RangeDropdown(range.value) { range.value = it }
                        } else if (intent.getStringExtra("fixture") in setOf("workout", "workout-populated")) {
                            val workout = remember {
                                Workout(id = UUID.fromString("a1000000-0000-0000-0000-000000000001"),
                                    globalId = UUID.fromString("a1000000-0000-0000-0000-000000000002"),
                                    name = "Preview workout", description = "",
                                    workoutComponents = if (intent.getStringExtra("fixture") == "workout-populated") listOf(exercise) else emptyList(),
                                    order = 0, creationDate = LocalDate.of(2026, 1, 1), type = 0)
                            }
                            WorkoutOverviewTab(
                                appViewModel = model, workout = workout, hasWorkoutRecord = false,
                                isCheckingWorkoutRecord = false, workoutResumeInfo = null, currentSelectedWorkoutId = null,
                                showRest = true, onShowRestChange = {}, hideDisabledWorkoutComponents = false,
                                onHideDisabledWorkoutComponentsChange = {}, selectedWorkoutComponents = emptyList(),
                                isSelectionModeActive = false, onEnableSelection = {}, onDisableSelection = {},
                                onSelectedComponentIdsChange = {}, pendingComponentBringIntoViewId = null,
                                onPendingComponentBringIntoViewConsumed = {}, onRequestStartWorkout = {}, onResumeWorkout = {},
                                onRequestDeleteIncompleteWorkout = {}, onRequestClearAllIncompleteSessions = {},
                                onSetWatchMotionCaptureEnabled = {}, onWorkoutComponentsReordered = {}, workoutSchedules = emptyList(),
                            )
                        } else if (intent.getStringExtra("fixture") in setOf("exercise", "exercise-running-multi")) {
                            val overviewExercise = if (intent.getStringExtra("fixture") == "exercise-running-multi") {
                                exercise.copy(
                                    exerciseType = ExerciseType.RUNNING,
                                    sets = listOf(
                                        RunningSet(UUID.fromString("a1000000-0000-0000-0000-000000000041")),
                                        RunningSet(UUID.fromString("a1000000-0000-0000-0000-000000000042")),
                                    ),
                                )
                            } else exercise
                            ExerciseOverviewTab(
                                appViewModel = model, workoutId = UUID.fromString("a1000000-0000-0000-0000-000000000001"),
                                exercise = overviewExercise, sets = overviewExercise.sets, equipments = emptyList(), selectedEquipmentId = null,
                                showRest = true, onShowRestChange = {}, selectedSets = emptyList(),
                                isSelectionModeActive = false, onEnableSelection = {}, onDisableSelection = {},
                                onSelectedSetIdsChange = {}, onSetsReordered = {}, pendingSetBringIntoViewId = null,
                                onPendingSetBringIntoViewConsumed = {},
                            )
                        } else WorkoutsGearTab(
                            equipments = listOf(barbell), accessories = emptyList(),
                            selectedEquipments = emptyList(), selectedAccessories = emptyList(),
                            isEquipmentSelectionModeActive = false, isAccessorySelectionModeActive = false,
                            appViewModel = model, onEquipmentSelectionChange = {}, onAccessorySelectionChange = {},
                            onEquipmentSelectionModeChange = {}, onAccessorySelectionModeChange = {},
                        )
                    }
                }
                }
            }
        }
    }
}
