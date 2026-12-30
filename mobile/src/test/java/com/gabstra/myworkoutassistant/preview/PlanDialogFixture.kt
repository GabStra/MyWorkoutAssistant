package com.gabstra.myworkoutassistant.preview

import android.app.Application
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.tooling.preview.Preview
import com.gabstra.myworkoutassistant.AppViewModel
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.composables.EditPlanNameDialog
import com.gabstra.myworkoutassistant.composables.MoveWorkoutDialog
import com.gabstra.myworkoutassistant.composables.MoveExercisesToWorkoutDialog
import com.gabstra.myworkoutassistant.composables.WeightPickerDialog
import com.gabstra.myworkoutassistant.composables.WorkoutPlanNameDialog
import com.gabstra.myworkoutassistant.shared.UNASSIGNED_PLAN_NAME
import com.gabstra.myworkoutassistant.shared.WorkoutPlan
import com.gabstra.myworkoutassistant.shared.Workout
import com.gabstra.myworkoutassistant.screens.PlansScreen
import com.gabstra.myworkoutassistant.ui.theme.MyWorkoutAssistantTheme
import java.util.UUID
import java.time.LocalDate

@Preview(name = "Edit plan EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Edit plan IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun EditPlanDialogFixturePreview() {
    val application = LocalContext.current.applicationContext as Application
    val viewModel = remember { AppViewModel(application) }
    MyWorkoutAssistantTheme {
        PlansScreen(viewModel)
        EditPlanNameDialog(true, "Strength and conditioning", onDismiss = {}, onConfirm = { _, _, _ -> })
    }
}

@Preview(name = "Edit plan error EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Edit plan error IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun EditPlanErrorFixturePreview() {
    val application = LocalContext.current.applicationContext as Application
    val viewModel = remember { AppViewModel(application) }
    MyWorkoutAssistantTheme {
        PlansScreen(viewModel)
        EditPlanNameDialog(true, "Strength", errorMessage = stringResource(R.string.loc_plan_error_save),
            onDismiss = {}, onConfirm = { _, _, _ -> })
    }
}

@Preview(name = "Move workout EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Move workout IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun MoveWorkoutDialogFixturePreview() {
    val application = LocalContext.current.applicationContext as Application
    val viewModel = remember { AppViewModel(application) }
    MyWorkoutAssistantTheme {
        PlansScreen(viewModel)
        MoveWorkoutDialog(
            show = true, workoutName = "Upper-body strength", availablePlans = listOf(
                WorkoutPlan(UUID(0, 1), "Strength and conditioning", emptyList(), 0),
                WorkoutPlan(UUID(0, 2), "Weekly mobility", emptyList(), 1),
            ),
            onDismiss = {}, onMoveToPlan = {}, onCreateNewPlan = {},
        )
    }
}

@Preview(name = "Weight picker EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Weight picker IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun WeightPickerDialogFixturePreview() {
    val application = LocalContext.current.applicationContext as Application
    val viewModel = remember { AppViewModel(application) }
    MyWorkoutAssistantTheme {
        PlansScreen(viewModel)
        WeightPickerDialog(
            combinations = listOf(20.0 to "20.00 kg", 25.0 to "25.00 kg", 30.0 to "30.00 kg"),
            filter = "", selectedWeight = 25.0, onFilterChange = {}, onDismissRequest = {}, onSelect = {},
        )
    }
}

@Preview(name = "Move exercises EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Move exercises IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun MoveExercisesDialogFixturePreview() {
    val application = LocalContext.current.applicationContext as Application
    val viewModel = remember { AppViewModel(application) }
    val workouts = listOf("Current workout", "Mobility and recovery").mapIndexed { index, name ->
        Workout(
            id = UUID(0, index.toLong()), globalId = UUID(1, index.toLong()), name = name,
            description = "", workoutComponents = emptyList(), order = index,
            creationDate = LocalDate.of(2026, 1, 1), type = 0,
        )
    }
    MyWorkoutAssistantTheme {
        PlansScreen(viewModel)
        MoveExercisesToWorkoutDialog(
            show = true, onDismiss = {}, workouts = workouts, workoutPlans = emptyList(),
            currentWorkout = workouts.first(), onMove = {},
        )
    }
}

@Preview(name = "Move workout error EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Move workout error IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun MoveWorkoutErrorFixturePreview() {
    val application = LocalContext.current.applicationContext as Application
    val viewModel = remember { AppViewModel(application) }
    MyWorkoutAssistantTheme {
        PlansScreen(viewModel)
        MoveWorkoutDialog(
            show = true, workoutName = "Upper-body strength",
            availablePlans = listOf(WorkoutPlan(UUID(0, 1), "Strength and conditioning", emptyList(), 0)),
            errorMessage = stringResource(R.string.loc_workout_plan_move_unavailable),
            onDismiss = {}, onMoveToPlan = {}, onCreateNewPlan = {},
        )
    }
}

@Preview(name = "Reserved plan name EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Reserved plan name IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun ReservedPlanNameFixturePreview() {
    val application = LocalContext.current.applicationContext as Application
    val viewModel = remember { AppViewModel(application) }
    MyWorkoutAssistantTheme {
        PlansScreen(viewModel)
        WorkoutPlanNameDialog(
            show = true, initialName = UNASSIGNED_PLAN_NAME,
            onDismiss = {}, onConfirm = {},
        )
    }
}
