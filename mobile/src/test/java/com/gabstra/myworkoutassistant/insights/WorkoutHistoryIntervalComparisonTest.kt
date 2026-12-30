package com.gabstra.myworkoutassistant.insights

import java.time.LocalDate
import java.util.UUID
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class WorkoutHistoryIntervalComparisonTest {
    private fun session(day: Int, workout: String, watts: Int, done: Boolean = true) = HistorySession(
        id = UUID.randomUUID(), globalId = UUID.randomUUID(), date = LocalDate.of(2026, 1, day), time = null,
        workoutName = workout, isDone = done, finishedEarly = false, imported = false,
        durationSeconds = null, averageBpm = null, peakBpm = null, signals = emptyList(),
        exercises = listOf(
            HistoryExercise(
                exerciseId = UUID.randomUUID(), definitionId = null, name = "Main", muscles = emptyList(),
                secondaryMuscles = emptyList(), plan = null, restSeconds = emptyList(),
                sets = listOf(HistorySet(line = "power avg $watts W", isWork = true, interval = true)),
            )
        ),
    )

    @Test
    fun `puts the last earlier finished session of the same workout beside each one`() {
        val compared = withPreviousIntervals(
            listOf(session(4, "HIIT", 200), session(3, "LISS", 120), session(2, "HIIT", 90, done = false),
                session(1, "HIIT", 180))
        )

        assertEquals(listOf("Previous HIIT on 2026-01-01:", "Main: power avg 180 W"), compared[0].previousIntervals)
        assertTrue(compared[1].previousIntervals.isEmpty())
        assertTrue(compared[3].previousIntervals.isEmpty())
        assertTrue(compared[0].render().endsWith("Main: power avg 180 W"))
    }
}
