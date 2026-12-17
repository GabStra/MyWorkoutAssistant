package com.gabstra.myworkoutassistant.preview

import androidx.compose.foundation.layout.Column
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.tooling.preview.Preview
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.composables.CyclingPowerHistoryCard
import com.gabstra.myworkoutassistant.composables.HeartRateSessionCard
import com.gabstra.myworkoutassistant.composables.SetTable
import com.gabstra.myworkoutassistant.composables.WeightPickerDialog
import com.gabstra.myworkoutassistant.composables.SetTablePresentation
import com.gabstra.myworkoutassistant.composables.SetTableRowUiModel
import com.gabstra.myworkoutassistant.heart_rate.analyzeHeartRateSession
import com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerHistorySample
import com.gabstra.myworkoutassistant.ui.theme.MyWorkoutAssistantTheme
import com.gabstra.myworkoutassistant.workout.HeartRateLinearChart

@Preview(name = "Review table with load unit")
@Composable
private fun ReviewTableUnitLabelPreview() {
    MyWorkoutAssistantTheme {
        val rows = listOf(
            SetTableRowUiModel.Data(identifier = "1", primaryValue = "60 kg", secondaryValue = "8"),
            SetTableRowUiModel.Data(identifier = "2", primaryValue = "62.5 kg", secondaryValue = "6"),
        )
        Column {
            SetTable(rows = rows, presentation = SetTablePresentation.REVIEW)
            SetTable(rows = rows, presentation = SetTablePresentation.COMPACT)
            SetTable(rows = rows, presentation = SetTablePresentation.WORKOUT)
        }
    }
}

@Preview(name = "Heart rate history units")
@Composable
private fun HeartRateHistoryUnitLabelPreview() {
    val analysis = remember {
        val readings = List(120) { 90 + it % 80 }
        requireNotNull(analyzeHeartRateSession(readings, readings.size, userAge = 35))
    }
    MyWorkoutAssistantTheme {
        HeartRateSessionCard(
            title = stringResource(R.string.history_hr_during_workout),
            analysis = analysis,
            userAge = 35,
            caloriesBurned = 124,
            sweatLossMl = 350,
            fluidsToReplaceMl = 500,
            skinTempStartC = 32.0f,
            skinTempMaxC = 34.0f,
            hrvRmssdMs = 42.0,
        )
    }
}

@Preview(name = "Live pulse and cycling power units")
@Composable
private fun WorkoutMetricsUnitLabelPreview() {
    MyWorkoutAssistantTheme {
        Column {
            HeartRateLinearChart(heartRate = 148, age = 35)
            CyclingPowerHistoryCard(
                samples = listOf(CyclingPowerHistorySample(1000L, 182, null, null)),
                onInteractionChange = {},
            )
        }
    }
}

@Preview(name = "Weight and distance headings")
@Composable
private fun DistanceUnitLabelPreview() {
    MyWorkoutAssistantTheme {
        Column {
            SetTable(
                rows = listOf(SetTableRowUiModel.Data("1", "25 kg", "40", "LOAD", "DISTANCE")),
            )
            SetTable(
                rows = listOf(SetTableRowUiModel.Data("1", "5.00", primaryLabel = "RUN_DISTANCE")),
            )
        }
    }
}

@Preview(name = "Weight picker heading")
@Composable
private fun PickerUnitLabelPreview() {
    MyWorkoutAssistantTheme {
        WeightPickerDialog(
            combinations = listOf(20.0 to "20.00 kg", 25.0 to "12.5 x 2"),
            filter = "", selectedWeight = 25.0, onFilterChange = {}, onDismissRequest = {}, onSelect = {},
        )
    }
}
