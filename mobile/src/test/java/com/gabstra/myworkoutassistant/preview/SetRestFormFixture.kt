package com.gabstra.myworkoutassistant.preview

import android.app.Application
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.foundation.rememberScrollState
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.tooling.preview.Preview
import com.gabstra.myworkoutassistant.AppViewModel
import com.gabstra.myworkoutassistant.screens.RestForm
import com.gabstra.myworkoutassistant.screens.RestSetForm
import com.gabstra.myworkoutassistant.screens.SetForm
import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.sets.BodyWeightSet
import com.gabstra.myworkoutassistant.shared.sets.EnduranceSet
import com.gabstra.myworkoutassistant.shared.sets.RestSet
import com.gabstra.myworkoutassistant.shared.sets.TimedDurationSet
import com.gabstra.myworkoutassistant.shared.sets.WeightSet
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Rest
import com.gabstra.myworkoutassistant.ui.theme.MyWorkoutAssistantTheme
import java.util.UUID

private val equipmentId = UUID.fromString("babe5d97-a86d-4ec2-84b6-634034aa847c")

private fun sampleExercise(type: ExerciseType) = Exercise(
    id = UUID.fromString("bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"),
    enabled = true,
    name = when (type) {
        ExerciseType.WEIGHT -> "Barbell bench press"
        ExerciseType.BODY_WEIGHT -> "Pull-up"
        ExerciseType.COUNTUP -> "Stationary bike"
        ExerciseType.COUNTDOWN -> "Plank"
        ExerciseType.RUNNING -> "Easy run"
    },
    notes = "Controlled tempo",
    sets = emptyList(),
    exerciseType = type,
    minReps = 8,
    maxReps = 12,
    lowerBoundMaxHRPercent = null,
    upperBoundMaxHRPercent = null,
    equipmentId = equipmentId,
    bodyWeightPercentage = null,
)

@Composable
private fun SetFormFixture(type: ExerciseType, editing: Boolean, scrollOffset: Int = 0) {
    val application = LocalContext.current.applicationContext as Application
    // AppViewModel starts with an empty store; previews never call loadWorkoutStore or save callbacks.
    val viewModel = remember { AppViewModel(application) }
    val exercise = remember(type) { sampleExercise(type) }
    val set = remember(type, editing) {
        if (!editing) null else when (type) {
            ExerciseType.WEIGHT -> WeightSet(UUID.fromString("cccccccc-cccc-cccc-cccc-cccccccccccc"), 10, 60.0)
            ExerciseType.BODY_WEIGHT -> BodyWeightSet(UUID.fromString("cccccccc-cccc-cccc-cccc-cccccccccccc"), 8, 5.0)
            ExerciseType.COUNTUP -> EnduranceSet(UUID.fromString("cccccccc-cccc-cccc-cccc-cccccccccccc"), 600_000, true, false)
            ExerciseType.COUNTDOWN -> TimedDurationSet(UUID.fromString("cccccccc-cccc-cccc-cccc-cccccccccccc"), 60_000, true, false)
            ExerciseType.RUNNING -> null
        }
    }
    MyWorkoutAssistantTheme {
        SetForm(
            viewModel = viewModel,
            onSetUpsert = {},
            onCancel = {},
            set = set,
            exerciseType = type,
            exercise = exercise,
            scrollState = rememberScrollState(scrollOffset),
        )
    }
}

@Preview(name = "Add weight set EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Add weight set IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun AddWeightSetPreview() = SetFormFixture(ExerciseType.WEIGHT, false)

@Preview(name = "Edit weight set EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Edit weight set IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun EditWeightSetPreview() = SetFormFixture(ExerciseType.WEIGHT, true)

@Preview(name = "Add bodyweight set EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Add bodyweight set IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun AddBodyweightSetPreview() = SetFormFixture(ExerciseType.BODY_WEIGHT, false)

@Preview(name = "Edit bodyweight set EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Edit bodyweight set IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun EditBodyweightSetPreview() = SetFormFixture(ExerciseType.BODY_WEIGHT, true)

@Preview(name = "Add endurance set EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Add endurance set IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun AddEnduranceSetPreview() = SetFormFixture(ExerciseType.COUNTUP, false)

@Preview(name = "Edit endurance set EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Edit endurance set IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun EditEnduranceSetPreview() = SetFormFixture(ExerciseType.COUNTUP, true)

@Preview(name = "Add timed set EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Add timed set IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun AddTimedSetPreview() = SetFormFixture(ExerciseType.COUNTDOWN, false)

@Preview(name = "Timed set bottom EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Timed set bottom IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun TimedSetBottomPreview() = SetFormFixture(ExerciseType.COUNTDOWN, false, 20000)

@Preview(name = "Endurance set bottom EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Endurance set bottom IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun EnduranceSetBottomPreview() = SetFormFixture(ExerciseType.COUNTUP, false, 20000)

@Preview(name = "Edit timed set EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Edit timed set IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun EditTimedSetPreview() = SetFormFixture(ExerciseType.COUNTDOWN, true)

@Preview(name = "Add rest EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Add rest IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun AddRestPreview() {
    MyWorkoutAssistantTheme { RestForm(onRestUpsert = {}, onCancel = {}) }
}

@Preview(name = "Edit rest EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Edit rest IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun EditRestPreview() {
    MyWorkoutAssistantTheme {
        RestForm(
            onRestUpsert = {},
            onCancel = {},
            rest = Rest(UUID.fromString("dddddddd-dddd-dddd-dddd-dddddddddddd"), true, 90),
        )
    }
}

@Preview(name = "Add between-set rest EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Add between-set rest IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun AddRestSetPreview() {
    MyWorkoutAssistantTheme { RestSetForm(onRestSetUpsert = {}, onCancel = {}) }
}

@Preview(name = "Edit between-set rest EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Edit between-set rest IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun EditRestSetPreview() {
    MyWorkoutAssistantTheme {
        RestSetForm(
            onRestSetUpsert = {},
            onCancel = {},
            restSet = RestSet(UUID.fromString("eeeeeeee-eeee-eeee-eeee-eeeeeeeeeeee"), 90),
        )
    }
}
