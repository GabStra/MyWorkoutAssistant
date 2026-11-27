package com.gabstra.myworkoutassistant.shared.workout.timer

import androidx.compose.runtime.mutableStateOf
import com.gabstra.myworkoutassistant.shared.setdata.TimedDurationSetData
import com.gabstra.myworkoutassistant.shared.sets.TimedDurationSet
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutState
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.test.advanceTimeBy
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalDateTime
import java.util.UUID

@OptIn(ExperimentalCoroutinesApi::class)
class WorkoutTimerServiceGlobalPauseTest {

    private fun timedState(setId: UUID): WorkoutState.Set = WorkoutState.Set(
        exerciseId = UUID.randomUUID(),
        set = TimedDurationSet(setId, timeInMillis = 10_000, autoStart = false, autoStop = true),
        setIndex = 0u,
        previousSetData = null,
        currentSetDataState = mutableStateOf(
            TimedDurationSetData(10_000, 10_000, autoStart = false, autoStop = true)
        ),
        hasNoHistory = true,
        startTime = LocalDateTime.now(),
        skipped = false,
        currentBodyWeight = 70.0,
        streak = 0,
        progressionState = null,
        isWarmupSet = false,
        equipmentId = null,
    )

    @Test
    fun wholeWorkoutPause_freezesTimerAndResumesWithoutJumpingPausedTime() = runTest {
        val setId = UUID.randomUUID()
        val state = timedState(setId)
        var workoutPaused = false
        val service = WorkoutTimerService(
            viewModelScope = backgroundScope,
            isPaused = { workoutPaused },
            monotonicNowMs = { testScheduler.currentTime },
        )
        service.registerTimer(
            state = state,
            callbacks = WorkoutTimerService.TimerCallbacks({}, {}, {}),
        )

        advanceTimeBy(1_200)
        runCurrent()
        val beforePause = (state.currentSetData as TimedDurationSetData).endTimer
        assertTrue(
            "expected about one second elapsed before pause, got $beforePause",
            beforePause in 8_500..9_000,
        )

        workoutPaused = true
        advanceTimeBy(3_000)
        runCurrent()
        val whilePaused = (state.currentSetData as TimedDurationSetData).endTimer
        assertEquals(beforePause, whilePaused)
        assertEquals(false, service.timerUiStates.value[setId]?.isRunning)

        workoutPaused = false
        advanceTimeBy(1_200)
        runCurrent()
        val afterResume = (state.currentSetData as TimedDurationSetData).endTimer
        // Only the ~1.2s of real running time is consumed; the three paused seconds are not.
        assertTrue(
            "expected <= 1.5s of progress after resume, before=$beforePause after=$afterResume",
            beforePause - afterResume <= 1_500,
        )
        assertTrue(
            "expected the timer to advance after resume, before=$beforePause after=$afterResume",
            afterResume < beforePause,
        )
        assertTrue(service.timerUiStates.value[setId]?.isRunning == true)
        assertNotNull(service.timerUiStates.value[setId])
    }
}
