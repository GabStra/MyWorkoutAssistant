package com.gabstra.myworkoutassistant.preview

import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.runtime.mutableStateOf
import androidx.compose.material3.Text
import androidx.compose.ui.tooling.preview.Preview
import com.gabstra.myworkoutassistant.screens.WorkoutForm
import com.gabstra.myworkoutassistant.screens.ScheduleDialog
import com.gabstra.myworkoutassistant.screens.BatchScheduleDialog
import com.gabstra.myworkoutassistant.composables.RecurringSessionDialog
import com.gabstra.myworkoutassistant.shared.Workout
import com.gabstra.myworkoutassistant.shared.WorkoutSchedule
import com.gabstra.myworkoutassistant.ui.theme.MyWorkoutAssistantTheme
import java.time.LocalDate
import java.util.UUID

@Preview(name = "New workout English", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "New workout Italian", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun NewWorkoutFormFixturePreview() {
    MyWorkoutAssistantTheme { WorkoutForm(onWorkoutUpsert = { _, _ -> }, onCancel = {}) }
}

@Preview(name = "Edit workout English", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Edit workout Italian", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun EditWorkoutFormFixturePreview() {
    MyWorkoutAssistantTheme {
        WorkoutForm(
            onWorkoutUpsert = { _, _ -> }, onCancel = {},
            workout = Workout(
                id = UUID.fromString("11111111-1111-1111-1111-111111111111"),
                globalId = UUID.fromString("22222222-2222-2222-2222-222222222222"),
                name = "Full body strength and conditioning", description = "A weekly strength workout",
                workoutComponents = emptyList(), order = 0, creationDate = LocalDate.of(2026, 1, 1), type = 0,
            ),
        )
    }
}

@Preview(name = "Edit recurring workout EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Edit recurring workout IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun EditRecurringWorkoutFixturePreview() {
    MyWorkoutAssistantTheme {
        WorkoutForm(
            onWorkoutUpsert = { _, _ -> }, onCancel = {},
            workout = Workout(
                id = UUID.fromString("11111111-1111-1111-1111-111111111112"),
                globalId = UUID.fromString("22222222-2222-2222-2222-222222222223"),
                name = "Weekly strength", description = "Next training session",
                workoutComponents = emptyList(), order = 0, creationDate = LocalDate.of(2026, 1, 1), type = 0,
                recurringSessionId = UUID.fromString("33333333-3333-3333-3333-333333333333"), prescriptionOrdinal = 2,
            ),
        )
    }
}

@Preview(name = "Add schedule English", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Add schedule Italian", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun ScheduleDialogFixturePreview() {
    MyWorkoutAssistantTheme {
        WorkoutForm(onWorkoutUpsert = { _, _ -> }, onCancel = {})
        ScheduleDialog(null, UUID.fromString("11111111-1111-1111-1111-111111111111"), emptyList(), {}, {})
    }
}

@Preview(name = "Batch schedule English", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Batch schedule Italian", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun BatchScheduleDialogFixturePreview() {
    MyWorkoutAssistantTheme {
        WorkoutForm(onWorkoutUpsert = { _, _ -> }, onCancel = {})
        BatchScheduleDialog(UUID.fromString("11111111-1111-1111-1111-111111111111"), emptyList(), {}, {})
    }
}

@Preview(name = "Manage recurring session EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Manage recurring session IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun RecurringSessionDialogFixturePreview() {
    val workouts = (1..3).map { index ->
        Workout(
            id = UUID(0, index.toLong()), globalId = UUID(1, index.toLong()),
            name = "Weekly strength", description = "", workoutComponents = emptyList(),
            order = index, creationDate = LocalDate.of(2026, 1, 1), type = 0,
            recurringSessionId = UUID(2, 1), prescriptionOrdinal = index,
        )
    }
    MyWorkoutAssistantTheme {
        WorkoutForm(onWorkoutUpsert = { _, _ -> }, onCancel = {})
        RecurringSessionDialog(
            family = workouts, attachableWorkouts = emptyList(), onRename = {},
            onUpdatePrescriptionLabel = { _, _ -> }, onAttach = {}, onDetach = {}, onDismiss = {},
        )
    }
}

@Preview(name = "Edit dated alarm EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Edit dated alarm IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun EditDatedScheduleFixturePreview() {
    val workoutId = UUID.fromString("11111111-1111-1111-1111-111111111111")
    val savedDate = remember { mutableStateOf<LocalDate?>(null) }
    val fixtureDate = remember { LocalDate.now().plusDays(7) }
    MyWorkoutAssistantTheme {
        WorkoutForm(onWorkoutUpsert = { _, _ -> }, onCancel = {})
        if (savedDate.value != null) Text("Saved date: ${savedDate.value}") else ScheduleDialog(
            WorkoutSchedule(id = UUID.fromString("44444444-4444-4444-4444-444444444444"),
                workoutId = workoutId, label = "Morning", hour = 8, minute = 0,
                daysOfWeek = 0, specificDate = fixtureDate),
            workoutId, emptyList(), {}, {
                check(it.specificDate == fixtureDate) { "Alarm date changed on save" }
                savedDate.value = it.specificDate
            },
        )
    }
}
