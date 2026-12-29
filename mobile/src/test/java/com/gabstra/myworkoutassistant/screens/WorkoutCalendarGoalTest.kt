package com.gabstra.myworkoutassistant.screens

import android.app.Application
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.test.junit4.v2.createComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.test.core.app.ApplicationProvider
import com.gabstra.myworkoutassistant.AppViewModel
import com.gabstra.myworkoutassistant.shared.DailyWorkoutGoal
import com.gabstra.myworkoutassistant.shared.ScheduledWorkout
import com.gabstra.myworkoutassistant.shared.WeeklyProgressSnapshot
import com.gabstra.myworkoutassistant.shared.Workout
import com.gabstra.myworkoutassistant.ui.theme.MyWorkoutAssistantTheme
import com.kizitonwose.calendar.core.CalendarDay
import com.kizitonwose.calendar.core.DayPosition
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import java.time.LocalDate
import java.util.UUID

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [35], qualifiers = "it")
class WorkoutCalendarGoalTest {
    @get:Rule val compose = createComposeRule()

    @Test fun sameDayPartialProgressAndNextMonthSchedule() {
        val app = ApplicationProvider.getApplicationContext<Application>()
        val model = AppViewModel(app)
        val today = LocalDate.now()
        val future = today.plusMonths(1).withDayOfMonth(14)
        val selected = mutableStateOf(CalendarDay(today, DayPosition.MonthDate))
        fun workout(name: String) = Workout(
            id = UUID.randomUUID(), name = name, description = "", workoutComponents = emptyList(),
            order = 0, creationDate = today, globalId = UUID.randomUUID(), type = 0,
        )
        val goals = mapOf(
            today to DailyWorkoutGoal(listOf(
                ScheduledWorkout(workout("Run A"), true), ScheduledWorkout(workout("Strength A"), false)
            )),
            future to DailyWorkoutGoal(listOf(ScheduledWorkout(workout("Run B"), false))),
        )
        compose.setContent {
            MyWorkoutAssistantTheme {
                WorkoutsStatusTab(
                    isLoading = false, hasObjectives = false, selectedDate = selected.value,
                    selectedWeekStart = selected.value.date, selectedWeekEnd = selected.value.date.plusDays(6),
                    completedWeekStarts = emptySet(), selectedWeekSessionsByDate = emptyMap(),
                    weeklyProgressSnapshot = WeeklyProgressSnapshot(), appViewModel = model,
                    onDayClicked = { _, day -> selected.value = day },
                    activityKindForDay = { WorkoutCalendarActivityKind.NONE },
                    onSaveWeeklyProgressSelection = {}, onClearWeeklyProgressSelection = {},
                    dailyGoals = goals,
                )
            }
        }
        compose.onNodeWithText("1/2").assertExists()
        compose.onNodeWithText("Completati 1 su 2").assertExists()
        compose.onNodeWithText("Run A").assertExists()
        compose.onNodeWithText("Completato").assertExists()
        compose.onNodeWithText("Strength A").assertExists()
        compose.onNodeWithText("Da fare oggi").assertExists()
        compose.onNodeWithContentDescription("Mese successivo").performClick()
        compose.onNodeWithText("0/1").performClick()
        compose.onNodeWithText("Run B").assertExists()
        compose.onNodeWithText("In programma").assertExists()
        compose.onNodeWithText("Run A").assertDoesNotExist()
        assertEquals(future, selected.value.date)
    }
}
