package com.gabstra.myworkoutassistant.screens

import com.gabstra.myworkoutassistant.shared.workout.completion.CompletionPushState
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutState
import java.time.LocalDateTime
import java.util.UUID
import org.junit.Assert.assertEquals
import org.junit.Test

class WorkoutCompletionExitGateTest {

    private val sessionStart = LocalDateTime.of(2026, 11, 26, 18, 30, 0)
    private val nextSessionStart = LocalDateTime.of(2026, 11, 27, 7, 0, 0)
    private val historyId = UUID.randomUUID()
    private val completed = WorkoutState.Completed(sessionStart)

    @Test
    fun activeWorkoutStillUsesTheLeaveConfirmationPath() {
        assertEquals(
            WorkoutLeaveDecision.CONFIRM_LEAVE,
            resolveWorkoutLeaveDecision(WorkoutState.Preparing(false), CompletionPushState.Idle)
        )
    }

    @Test
    fun completedWithRunningCompletionIsBlocked() {
        assertEquals(
            WorkoutLeaveDecision.BLOCK_UNTIL_COMPLETION_SAVED,
            resolveWorkoutLeaveDecision(
                completed,
                CompletionPushState.Running(sessionStart, historyId, attemptId = 1)
            )
        )
    }

    @Test
    fun completedWithFailedCompletionIsBlocked() {
        assertEquals(
            WorkoutLeaveDecision.BLOCK_UNTIL_COMPLETION_SAVED,
            resolveWorkoutLeaveDecision(
                completed,
                CompletionPushState.Failed(sessionStart, historyId, attemptId = 1)
            )
        )
    }

    @Test
    fun completedWithIdleCompletionIsBlocked() {
        assertEquals(
            WorkoutLeaveDecision.BLOCK_UNTIL_COMPLETION_SAVED,
            resolveWorkoutLeaveDecision(completed, CompletionPushState.Idle)
        )
    }

    @Test
    fun completedWithSucceededCompletionForThisSessionMayExit() {
        assertEquals(
            WorkoutLeaveDecision.EXIT_AFTER_COMPLETION,
            resolveWorkoutLeaveDecision(
                completed,
                CompletionPushState.Succeeded(sessionStart, historyId, attemptId = 1)
            )
        )
    }

    @Test
    fun succeededCompletionForAnotherSessionDoesNotUnlockExit() {
        assertEquals(
            WorkoutLeaveDecision.BLOCK_UNTIL_COMPLETION_SAVED,
            resolveWorkoutLeaveDecision(
                completed,
                CompletionPushState.Succeeded(nextSessionStart, historyId, attemptId = 1)
            )
        )
    }
}
