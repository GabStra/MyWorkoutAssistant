package com.gabstra.myworkoutassistant.screens

import com.gabstra.myworkoutassistant.shared.WorkoutHistory
import java.time.LocalDateTime
import java.time.ZoneOffset
import java.util.UUID
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class WearCompletionDurabilityFilterTest {

    private val workoutGlobalId = UUID.randomUUID()
    private val otherWorkoutGlobalId = UUID.randomUUID()
    private val sessionStart = LocalDateTime.of(2026, 11, 26, 18, 30, 0, 900_000_000)

    @Test
    fun sameWorkoutSameStoredSecondIsAccepted() {
        val row = history(
            globalId = workoutGlobalId,
            start = sessionStart.withNano(0),
            isDone = true,
        )
        assertTrue(isDurableCompletionRow(row, workoutGlobalId, sessionStart.toEpochSecond(ZoneOffset.UTC)))
    }

    @Test
    fun anotherWorkoutInTheSameSecondIsRejected() {
        val row = history(
            globalId = otherWorkoutGlobalId,
            start = sessionStart.withNano(0),
            isDone = true,
        )
        assertFalse(
            "A different workout's session must never prove this session's save",
            isDurableCompletionRow(row, workoutGlobalId, sessionStart.toEpochSecond(ZoneOffset.UTC))
        )
    }

    @Test
    fun sameWorkoutAtAnotherSecondIsRejected() {
        val row = history(
            globalId = workoutGlobalId,
            start = sessionStart.plusSeconds(1).withNano(0),
            isDone = true,
        )
        assertFalse(isDurableCompletionRow(row, workoutGlobalId, sessionStart.toEpochSecond(ZoneOffset.UTC)))
    }

    @Test
    fun inProgressRowIsRejected() {
        val row = history(
            globalId = workoutGlobalId,
            start = sessionStart.withNano(0),
            isDone = false,
        )
        assertFalse(isDurableCompletionRow(row, workoutGlobalId, sessionStart.toEpochSecond(ZoneOffset.UTC)))
    }

    private fun history(
        globalId: UUID,
        start: LocalDateTime,
        isDone: Boolean,
    ) = WorkoutHistory(
        id = UUID.randomUUID(),
        workoutId = UUID.randomUUID(),
        date = start.toLocalDate(),
        time = start.toLocalTime(),
        startTime = start,
        duration = 60,
        heartBeatRecords = emptyList(),
        isDone = isDone,
        hasBeenSentToHealth = false,
        globalId = globalId,
    )
}