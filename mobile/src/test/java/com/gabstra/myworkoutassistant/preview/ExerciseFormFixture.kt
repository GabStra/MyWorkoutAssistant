package com.gabstra.myworkoutassistant.preview

import android.app.Application
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.tooling.preview.Preview
import com.gabstra.myworkoutassistant.AppViewModel
import com.gabstra.myworkoutassistant.screens.ExerciseForm
import com.gabstra.myworkoutassistant.screens.SupersetForm
import com.gabstra.myworkoutassistant.screens.ExerciseDefinitionForm
import com.gabstra.myworkoutassistant.screens.ExerciseLibraryPickerScreen
import com.gabstra.myworkoutassistant.ui.theme.MyWorkoutAssistantTheme
import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.ProgressionMode
import com.gabstra.myworkoutassistant.shared.ExerciseDefinition
import com.gabstra.myworkoutassistant.shared.MuscleGroup
import com.gabstra.myworkoutassistant.shared.running.RunningEnvironment
import com.gabstra.myworkoutassistant.shared.running.RunningPrescription
import com.gabstra.myworkoutassistant.shared.running.RunningTargetType
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Superset
import com.gabstra.myworkoutassistant.shared.sets.WeightSet
import com.gabstra.myworkoutassistant.shared.equipments.AccessoryEquipment
import com.gabstra.myworkoutassistant.shared.equipments.Barbell
import com.gabstra.myworkoutassistant.shared.equipments.Plate
import java.util.UUID

@Preview(name = "New exercise English", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "New exercise Italian", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun NewExerciseFormFixturePreview() {
    val application = LocalContext.current.applicationContext as Application
    val viewModel = remember { AppViewModel(application) }
    MyWorkoutAssistantTheme {
        ExerciseForm(viewModel = viewModel, onExerciseUpsert = { _, _ -> }, onCancel = {})
    }
}

@Preview(name = "New superset English", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "New superset Italian", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun NewSupersetFormFixturePreview() {
    val application = LocalContext.current.applicationContext as Application
    val viewModel = remember { AppViewModel(application) }
    MyWorkoutAssistantTheme {
        SupersetForm(viewModel = viewModel, onSupersetUpsert = {}, onCancel = {}, availableExercises = emptyList())
    }
}

@Preview(name = "Edit running exercise English", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Edit running exercise Italian", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun RunningExerciseFormFixturePreview() {
    val application = LocalContext.current.applicationContext as Application
    val viewModel = remember { AppViewModel(application) }
    val exercise = remember {
        Exercise(
            id = UUID.fromString("a1000000-0000-0000-0000-000000000022"),
            enabled = true, name = "Easy run", notes = "", sets = emptyList(),
            exerciseType = ExerciseType.RUNNING, minReps = 0, maxReps = 0,
            lowerBoundMaxHRPercent = null, upperBoundMaxHRPercent = null,
            equipmentId = null, bodyWeightPercentage = null, progressionMode = ProgressionMode.OFF,
            runningPrescription = RunningPrescription(RunningEnvironment.OUTDOOR, RunningTargetType.DISTANCE, 5000.0),
        )
    }
    MyWorkoutAssistantTheme {
        ExerciseForm(viewModel = viewModel, exercise = exercise, onExerciseUpsert = { _, _ -> }, onCancel = {})
    }
}

@Preview(name = "Edit strength exercise English", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Edit strength exercise Italian", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun StrengthExerciseFormFixturePreview() {
    val application = LocalContext.current.applicationContext as Application
    val viewModel = remember { AppViewModel(application) }
    val exercise = remember {
        Exercise(id = UUID.fromString("a1000000-0000-0000-0000-000000000023"), enabled = true,
            name = "Bench press", notes = "", sets = emptyList(), exerciseType = ExerciseType.WEIGHT,
            minReps = 6, maxReps = 10, lowerBoundMaxHRPercent = null, upperBoundMaxHRPercent = null,
            equipmentId = null, bodyWeightPercentage = null, progressionMode = ProgressionMode.DOUBLE_PROGRESSION,
            deloadWeightFactor = 0.85)
    }
    MyWorkoutAssistantTheme {
        ExerciseForm(viewModel = viewModel, exercise = exercise, onExerciseUpsert = { _, _ -> }, onCancel = {})
    }
}

@Preview(name = "Exercise accessories English", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Exercise accessories Italian", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun ExerciseAccessoriesFixturePreview() {
    val application = LocalContext.current.applicationContext as Application
    val barbellId = UUID.fromString("a1000000-0000-0000-0000-000000000024")
    val accessoryId = UUID.fromString("a1000000-0000-0000-0000-000000000025")
    val viewModel = remember {
        AppViewModel(application).apply {
            updateWorkoutStore(workoutStore.copy(
                equipments = listOf(Barbell(barbellId, "Olympic barbell", listOf(Plate(20.0, 40.0)), 400, 20.0)),
                accessoryEquipments = listOf(AccessoryEquipment(accessoryId, "Lifting straps"),
                    AccessoryEquipment(UUID.fromString("a1000000-0000-0000-0000-000000000026"), "Wrist wraps")),
            ), triggerSend = false)
        }
    }
    val exercise = remember {
        Exercise(id = UUID.fromString("a1000000-0000-0000-0000-000000000027"), enabled = true,
            name = "Bench press", notes = "", sets = emptyList(), exerciseType = ExerciseType.WEIGHT,
            minReps = 6, maxReps = 10, lowerBoundMaxHRPercent = null, upperBoundMaxHRPercent = null,
            equipmentId = barbellId, bodyWeightPercentage = null, requiredAccessoryEquipmentIds = listOf(accessoryId))
    }
    MyWorkoutAssistantTheme {
        ExerciseForm(viewModel = viewModel, exercise = exercise, onExerciseUpsert = { _, _ -> }, onCancel = {})
    }
}

@Preview(name = "Edit superset English", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Edit superset Italian", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun PopulatedSupersetFixturePreview() {
    val application = LocalContext.current.applicationContext as Application
    val viewModel = remember { AppViewModel(application) }
    val exercises = remember {
        listOf("Incline dumbbell press", "Single-arm cable row").mapIndexed { index, name ->
            Exercise(
                id = UUID.fromString("a1000000-0000-0000-0000-00000000002${index + 3}"),
                enabled = true, name = name, notes = "", exerciseType = ExerciseType.WEIGHT,
                sets = listOf(WeightSet(UUID.fromString("a1000000-0000-0000-0000-00000000003${index + 3}"), 10, 20.0)),
                minReps = 8, maxReps = 12, lowerBoundMaxHRPercent = null, upperBoundMaxHRPercent = null,
                equipmentId = null, bodyWeightPercentage = null, progressionMode = ProgressionMode.OFF,
            )
        }
    }
    val superset = remember { Superset(UUID.fromString("a1000000-0000-0000-0000-000000000025"), true, exercises, mapOf(exercises[0].id to 30, exercises[1].id to 90)) }
    MyWorkoutAssistantTheme {
        SupersetForm(viewModel = viewModel, superset = superset, availableExercises = exercises, onSupersetUpsert = {}, onCancel = {})
    }
}

@Preview(name = "Edit exercise definition English", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Edit exercise definition Italian", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun ReferencedExerciseDefinitionFixturePreview() {
    val definition = remember {
        ExerciseDefinition(
            id = UUID.fromString("a1000000-0000-0000-0000-000000000026"),
            name = "Incline dumbbell press", exerciseType = ExerciseType.WEIGHT,
            muscleGroups = setOf(MuscleGroup.FRONT_CHEST, MuscleGroup.FRONT_DELTOIDS),
        )
    }
    MyWorkoutAssistantTheme {
        ExerciseDefinitionForm(definition, emptyList(), emptyList(), true, onSave = {}, onCancel = {})
    }
}

@Preview(name = "Definition accessories English", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Definition accessories Italian", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun DefinitionAccessoriesFixturePreview() {
    val accessories = remember {
        listOf(AccessoryEquipment(UUID.fromString("a1000000-0000-0000-0000-000000000028"), "Lifting straps"),
            AccessoryEquipment(UUID.fromString("a1000000-0000-0000-0000-000000000029"), "Wrist wraps"))
    }
    val definition = remember {
        ExerciseDefinition(id = UUID.fromString("a1000000-0000-0000-0000-000000000030"),
            name = "Bench press", exerciseType = ExerciseType.WEIGHT)
    }
    MyWorkoutAssistantTheme {
        ExerciseDefinitionForm(definition, emptyList(), accessories, false, onSave = {}, onCancel = {})
    }
}

@Preview(name = "Exercise picker EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Exercise picker IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun ExercisePickerFixturePreview() {
    val definitions = remember {
        listOf("Incline dumbbell press", "Single-arm cable row", "Long-distance treadmill run").mapIndexed { index, name ->
            ExerciseDefinition(
                id = UUID.fromString("a1000000-0000-0000-0000-00000000004${index + 1}"),
                name = name,
                exerciseType = if (index == 2) ExerciseType.RUNNING else ExerciseType.WEIGHT,
            )
        }
    }
    MyWorkoutAssistantTheme {
        ExerciseLibraryPickerScreen(definitions, emptyList(), onSelect = {}, onCreate = {}, onCancel = {})
    }
}

@Preview(name = "Empty exercise picker EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Empty exercise picker IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun EmptyExercisePickerFixturePreview() {
    MyWorkoutAssistantTheme {
        ExerciseLibraryPickerScreen(emptyList(), emptyList(), onSelect = {}, onCreate = {}, onCancel = {})
    }
}
