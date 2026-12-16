package com.gabstra.myworkoutassistant.preview

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.tooling.preview.Preview
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.composables.HistoryImportCounts
import com.gabstra.myworkoutassistant.composables.HistoryImportSummary
import com.gabstra.myworkoutassistant.composables.StandardDialog
import com.gabstra.myworkoutassistant.ui.theme.MyWorkoutAssistantTheme
import com.gabstra.myworkoutassistant.shared.Workout
import com.gabstra.myworkoutassistant.shared.WorkoutHistory
import java.time.LocalDate
import java.time.LocalTime
import java.util.UUID

@Preview(name = "Import counts EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Import counts IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun HistoryImportCountsFixturePreview() {
    MyWorkoutAssistantTheme {
        Surface(modifier = Modifier.fillMaxSize()) {
            StandardDialog(
                onDismissRequest = {},
                title = stringResource(R.string.main_import_history_title),
                body = {
                    Column {
                        Text("Preview profile")
                        HistoryImportCounts(sessionCount = 1, setCount = 2)
                        HistoryImportCounts(sessionCount = 2, setCount = 1)
                    }
                },
                confirmText = stringResource(R.string.main_import_history_title),
                onConfirm = {},
                dismissText = stringResource(R.string.common_cancel),
            )
        }
    }
}

@Preview(name = "Import history list EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Import history list IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun HistoryImportListFixturePreview() {
    val workoutId = UUID.fromString("a1000000-0000-0000-0000-000000000051")
    val globalId = UUID.fromString("a1000000-0000-0000-0000-000000000052")
    val workout = Workout(
        id = workoutId, globalId = globalId, name = "Full body strength and conditioning",
        description = "", workoutComponents = emptyList(), order = 0,
        creationDate = LocalDate.of(2026, 1, 1), type = 0,
    )
    val histories = (1..9).map { day ->
        val date = LocalDate.of(2026, 12, day)
        WorkoutHistory(
            id = UUID(0, day.toLong()), workoutId = workoutId, globalId = globalId,
            date = date, time = LocalTime.NOON, startTime = date.atTime(LocalTime.NOON),
            duration = 2700, heartBeatRecords = emptyList(), isDone = true, hasBeenSentToHealth = false,
        )
    }
    MyWorkoutAssistantTheme {
        Surface(modifier = Modifier.fillMaxSize()) {
            StandardDialog(
                onDismissRequest = {}, title = stringResource(R.string.main_import_history_title),
                body = { HistoryImportSummary("Preview profile", histories, 27, listOf(workout)) },
                confirmText = stringResource(R.string.main_import_history_title), onConfirm = {},
                dismissText = stringResource(R.string.common_cancel),
            )
        }
    }
}
