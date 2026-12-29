package com.gabstra.myworkoutassistant.screens

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.test.junit4.v2.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import com.gabstra.myworkoutassistant.composables.WorkoutsCalendar
import com.gabstra.myworkoutassistant.shared.DailyWorkoutGoal
import com.gabstra.myworkoutassistant.shared.ScheduledWorkout
import com.gabstra.myworkoutassistant.shared.Workout
import com.gabstra.myworkoutassistant.ui.theme.MyWorkoutAssistantTheme
import com.github.takahirom.roborazzi.RoborazziOptions
import com.github.takahirom.roborazzi.RoborazziTaskType
import com.github.takahirom.roborazzi.captureRoboImage
import com.kizitonwose.calendar.core.CalendarDay
import com.kizitonwose.calendar.core.DayPosition
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode
import java.time.LocalDate
import java.util.UUID

@OptIn(com.github.takahirom.roborazzi.ExperimentalRoborazziApi::class)
@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(sdk = [35], qualifiers = "it-rIT-w390dp-h844dp-xxhdpi")
class CalendarGoalPreviewTest {
    @get:Rule val compose = createComposeRule()

    @Test fun dailyGoals() {
        val today = LocalDate.of(2027, 1, 20)
        val week = today.minusDays(2)
        fun workout(name: String) = Workout(
            id = UUID.randomUUID(), name = name, description = "", workoutComponents = emptyList(),
            order = 0, creationDate = today.minusMonths(1), globalId = UUID.randomUUID(), type = 0,
        )
        val run = workout("Run")
        val gym = workout("Gym")
        val goals = mapOf(8 to 2, 11 to 2, 13 to 1, 15 to 0, 18 to 2, 20 to 1, 22 to 0, 25 to 0, 27 to 0)
            .map { (day, count) -> today.withDayOfMonth(day) to DailyWorkoutGoal(
                listOf(ScheduledWorkout(run, count > 0), ScheduledWorkout(gym, count > 1))
            ) }.toMap()
        val schedule = mutableStateOf(goals)
        compose.setContent {
            MyWorkoutAssistantTheme {
                WorkoutsCalendar(
                    modifier = Modifier.testTag("month").fillMaxWidth().background(MaterialTheme.colorScheme.background),
                    selectedDate = CalendarDay(today, DayPosition.MonthDate),
                    selectedWeekStart = week,
                    selectedWeekEnd = week.plusDays(6),
                    dailyGoals = schedule.value,
                    currentDate = today,
                    onDayClicked = { _, _ -> },
                    activityKindForDay = {
                        if ((goals[it.date]?.completedCount ?: 0) > 0) WorkoutCalendarActivityKind.APP_OR_MIXED
                        else WorkoutCalendarActivityKind.NONE
                    },
                )
            }
        }
        fun monthHeight() = compose.onNodeWithTag("month").fetchSemanticsNode().size.height
        val plannedHeight = monthHeight()
        compose.onNodeWithTag("month").captureRoboImage(
            filePath = "build/outputs/roborazzi/calendar-goals.png",
            roborazziOptions = RoborazziOptions(taskType = RoborazziTaskType.Record),
        )

        val otherMonth = goals.mapKeys { (date, _) -> date.plusMonths(2) }
        compose.runOnIdle { schedule.value = otherMonth }
        val compactHeight = monthHeight()
        compose.onNodeWithTag("month").captureRoboImage(
            filePath = "build/outputs/roborazzi/calendar-no-plans.png",
            roborazziOptions = RoborazziOptions(taskType = RoborazziTaskType.Record),
        )
        compose.runOnIdle { schedule.value = emptyMap() }
        assertEquals(compactHeight, monthHeight())
        compose.runOnIdle { schedule.value = goals.filterKeys { it == today } }
        val oneWeekHeight = monthHeight()
        assertTrue(compactHeight < oneWeekHeight && oneWeekHeight < plannedHeight)
    }
}
