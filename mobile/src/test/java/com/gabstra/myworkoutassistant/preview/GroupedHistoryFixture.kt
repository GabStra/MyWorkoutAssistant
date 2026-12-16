package com.gabstra.myworkoutassistant.preview

import android.app.Application
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.ui.Modifier
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.tooling.preview.Preview
import androidx.test.core.app.ApplicationProvider
import com.gabstra.myworkoutassistant.AppViewModel
import com.gabstra.myworkoutassistant.healthconnect.external.ExternalHealthConnectSessionEntity
import com.gabstra.myworkoutassistant.screens.ExternalWorkoutStatusSessionEntry
import com.gabstra.myworkoutassistant.screens.WorkoutCalendarActivityKind
import com.gabstra.myworkoutassistant.screens.WorkoutsStatusTab
import com.gabstra.myworkoutassistant.shared.WeeklyProgressSnapshot
import com.gabstra.myworkoutassistant.shared.Workout
import com.gabstra.myworkoutassistant.ui.theme.MyWorkoutAssistantTheme
import com.kizitonwose.calendar.core.CalendarDay
import com.kizitonwose.calendar.core.DayPosition
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.LocalTime
import java.util.UUID

@Preview(name = "Grouped history IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun GroupedHistoryFixturePreview() {
    val application = ApplicationProvider.getApplicationContext<Application>()
    val viewModel = remember { AppViewModel(application) }
    val date = LocalDate.of(2026, 12, 7)
    val workout = remember {
        Workout(id = UUID.randomUUID(), globalId = UUID.randomUUID(), name = "Allenamento",
            description = "", workoutComponents = emptyList(), order = 0,
            creationDate = date, type = 0, timesCompletedInAWeek = 25)
    }
    val sessions = remember {
        listOf(LocalTime.of(10, 41), LocalTime.of(11, 40), LocalTime.of(12, 2), LocalTime.of(12, 25), LocalTime.of(13, 58), LocalTime.of(15, 50)).mapIndexed { index, time ->
            val start = LocalDateTime.of(date, time)
            ExternalWorkoutStatusSessionEntry(ExternalHealthConnectSessionEntity(
                id = "preview-$index", startTime = start, endTime = start.plusMinutes(20), date = date,
                time = time, durationSeconds = 1200, exerciseType = 79, exerciseTypeLabel = "Walking",
                title = null, sourcePackageName = "preview", sourceAppLabel = "Preview", isAppOwned = false,
                lastSyncedAt = start, averageHeartRate = null, minHeartRate = null, maxHeartRate = null,
                heartRateSampleCount = 0, hasHeartRateData = false, heartRateSamples = emptyList(),
            ))
        }
    }
    MyWorkoutAssistantTheme {
        Surface(modifier = Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) {
            WorkoutsStatusTab(
                isLoading = false, hasObjectives = true,
                selectedDate = CalendarDay(date, DayPosition.MonthDate), selectedWeekStart = date,
                selectedWeekEnd = date.plusDays(6), completedWeekStarts = emptySet(),
                selectedWeekSessionsByDate = mapOf(date to sessions),
                weeklyProgressSnapshot = WeeklyProgressSnapshot(
                    weeklyWorkoutsByActualTarget = mapOf(workout to (1 to 25)), objectiveProgress = 0.04,
                ),
                appViewModel = viewModel, onDayClicked = { _, _ -> },
                activityKindForDay = { if (it.date == date) WorkoutCalendarActivityKind.EXTERNAL_ONLY else WorkoutCalendarActivityKind.NONE },
                onSaveWeeklyProgressSelection = {}, onClearWeeklyProgressSelection = {},
                activityDates = setOf(date),
            )
        }
    }
}
