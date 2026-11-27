package com.gabstra.myworkoutassistant.composables

import androidx.compose.runtime.mutableStateOf
import com.gabstra.myworkoutassistant.shared.setdata.EnduranceSetData
import com.gabstra.myworkoutassistant.shared.setdata.TimedDurationSetData
import com.gabstra.myworkoutassistant.shared.sets.EnduranceSet
import com.gabstra.myworkoutassistant.shared.sets.TimedDurationSet
import com.gabstra.myworkoutassistant.shared.sets.WeightedEffortSet
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutState
import com.gabstra.myworkoutassistant.shared.workout.timer.WorkoutTimerService
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.collect
import kotlinx.coroutines.launch
import kotlinx.coroutines.test.advanceTimeBy
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalDateTime
import java.util.UUID

class ExerciseIndicatorProgressTest {

    private fun timedProgress(displayMillis: Int, startValue: Int = 10_000) =
        ExerciseIndicatorTimerProgress(
            timerKind = ExerciseIndicatorTimerKind.TIMED_DURATION,
            displayMillis = displayMillis,
            startValue = startValue,
        )

    private fun input(
        isCurrent: Boolean = true,
        currentTimerKind: ExerciseIndicatorTimerKind? = ExerciseIndicatorTimerKind.TIMED_DURATION,
        currentSetActive: Boolean = true,
        currentProgress: ExerciseIndicatorTimerProgress? = null,
        currentCompleted: Boolean = false,
        hasSelected: Boolean = false,
        selectedProgress: ExerciseIndicatorTimerProgress? = null,
        completed: Int = 0,
        total: Int = 4,
    ) = ExerciseIndicatorProgressInput(
        completedCount = completed,
        totalCount = total,
        isCurrentExercise = isCurrent,
        currentSetTimerKind = currentTimerKind,
        currentSetActive = currentSetActive,
        currentTimerProgress = currentProgress,
        currentSetCompleted = currentCompleted,
        hasSelectedTimerSet = hasSelected,
        selectedTimerProgress = selectedProgress,
    )

    @Test
    fun `timed duration segment advances as remaining time falls`() {
        val start = resolveExerciseIndicatorProgress(input(currentProgress = timedProgress(10_000)))
        val middle = resolveExerciseIndicatorProgress(input(currentProgress = timedProgress(5_000)))
        val end = resolveExerciseIndicatorProgress(input(currentProgress = timedProgress(0)))

        assertEquals(0f, start.baseProgress, 0.0001f)
        assertEquals(0.125f, middle.baseProgress, 0.0001f)
        assertEquals(0.25f, end.baseProgress, 0.0001f)
    }

    @Test
    fun `timed duration segment freezes while paused`() {
        val paused = timedProgress(6_000, startValue = 10_000)
        val first = resolveExerciseIndicatorProgress(input(currentProgress = paused))
        val afterAnotherComposition = resolveExerciseIndicatorProgress(input(currentProgress = paused))

        assertEquals(first.baseProgress, afterAnotherComposition.baseProgress, 0.0001f)
    }

    @Test
    fun `timed duration segment resets to its own progress on segment transition`() {
        val previousSetDone = resolveExerciseIndicatorProgress(
            input(
                completed = 1,
                currentProgress = timedProgress(0, startValue = 10_000),
            )
        )
        val nextSetStarted = resolveExerciseIndicatorProgress(
            input(
                completed = 2,
                currentProgress = timedProgress(10_000, startValue = 10_000),
            )
        )

        assertEquals(0.5f, previousSetDone.baseProgress, 0.0001f)
        assertEquals(0.5f, nextSetStarted.baseProgress, 0.0001f)
    }

    @Test
    fun `unstarted timed segment is not counted as completed`() {
        val layer = resolveExerciseIndicatorProgress(input(currentProgress = null))

        assertEquals(0f, layer.baseProgress, 0.0001f)
    }

    @Test
    fun `executed timed segment without live timer still reads as complete`() {
        val layer = resolveExerciseIndicatorProgress(
            input(currentProgress = null, currentCompleted = true)
        )

        assertEquals(0.25f, layer.baseProgress, 0.0001f)
    }

    @Test
    fun `non timer current set keeps filling its segment`() {
        val layer = resolveExerciseIndicatorProgress(
            input(currentTimerKind = null, currentProgress = null)
        )

        assertEquals(0.25f, layer.baseProgress, 0.0001f)
    }

    @Test
    fun `selected other exercise previews its next timed set`() {
        val layer = resolveExerciseIndicatorProgress(
            input(
                isCurrent = false,
                hasSelected = true,
                selectedProgress = timedProgress(2_500, startValue = 10_000),
                completed = 1,
            )
        )

        assertEquals(0.4375f, layer.baseProgress, 0.0001f)
    }

    @Test
    fun `rest on current exercise still previews its next timed set`() {
        val layer = resolveExerciseIndicatorProgress(
            input(
                isCurrent = true,
                currentTimerKind = null,
                currentSetActive = false,
                hasSelected = true,
                selectedProgress = timedProgress(5_000),
                completed = 1,
            )
        )

        assertEquals(0.375f, layer.baseProgress, 0.0001f)
    }

    @Test
    fun `timer kind mapping ignores rest and superset containers`() {
        fun uiState(type: WorkoutTimerService.TimerType) = WorkoutTimerService.TimerUiState(
            setId = UUID.randomUUID(),
            timerType = type,
            displaySeconds = 5,
            displayMillis = 5_000,
            startValue = 10_000,
            isRunning = true,
        )

        assertNull(indicatorTimerProgress(uiState(WorkoutTimerService.TimerType.REST)))
        assertNull(indicatorTimerProgress(uiState(WorkoutTimerService.TimerType.SUPERSET_CAP)))
        assertNull(
            indicatorTimerProgress(uiState(WorkoutTimerService.TimerType.SUPERSET_ROUND_CADENCE))
        )
        assertNull(indicatorTimerProgress(null as WorkoutTimerService.TimerUiState?))
        assertEquals(
            ExerciseIndicatorTimerKind.ENDURANCE,
            indicatorTimerProgress(uiState(WorkoutTimerService.TimerType.ENDURANCE_SET))?.timerKind,
        )
        assertNotNull(
            indicatorTimerProgress(uiState(WorkoutTimerService.TimerType.TIMED_DURATION_SET))
        )
    }

    private fun timerState(
        setId: UUID,
        type: WorkoutTimerService.TimerType,
        displayMillis: Int = 5_000,
    ) = WorkoutTimerService.TimerUiState(
        setId = setId,
        timerType = type,
        displaySeconds = displayMillis / 1000,
        displayMillis = displayMillis,
        startValue = 10_000,
        isRunning = true,
    )

    @Test
    fun `indicator timer states keep only per-set timed and endurance entries`() {
        val timedId = UUID.randomUUID()
        val enduranceId = UUID.randomUUID()
        val supersetId = UUID.randomUUID()
        val cadenceId = UUID.randomUUID()
        val restId = UUID.randomUUID()
        val states = mapOf(
            timedId to timerState(timedId, WorkoutTimerService.TimerType.TIMED_DURATION_SET),
            enduranceId to timerState(enduranceId, WorkoutTimerService.TimerType.ENDURANCE_SET),
            supersetId to timerState(supersetId, WorkoutTimerService.TimerType.SUPERSET_CAP),
            cadenceId to timerState(
                cadenceId,
                WorkoutTimerService.TimerType.SUPERSET_ROUND_CADENCE,
            ),
            restId to timerState(restId, WorkoutTimerService.TimerType.REST),
        )

        val filtered = states.filterExerciseIndicatorTimerStates()

        assertEquals(setOf(timedId, enduranceId), filtered.keys)
    }

    @Test
    fun `indicator timer flow ignores superset ticks and forwards set timer changes`() = runTest {
        val timedId = UUID.randomUUID()
        val supersetId = UUID.randomUUID()
        val source = MutableStateFlow(
            mapOf(
                timedId to timerState(
                    timedId,
                    WorkoutTimerService.TimerType.TIMED_DURATION_SET,
                    displayMillis = 10_000,
                ),
                supersetId to timerState(
                    supersetId,
                    WorkoutTimerService.TimerType.SUPERSET_CAP,
                    displayMillis = 5_000,
                ),
            )
        )
        val emissions = mutableListOf<Map<UUID, WorkoutTimerService.TimerUiState>>()
        backgroundScope.launch {
            source.exerciseIndicatorTimerUiStates().collect { emissions += it }
        }
        runCurrent()
        assertEquals(1, emissions.size)
        assertEquals(setOf(timedId), emissions.single().keys)

        source.value = source.value + (
            supersetId to timerState(
                supersetId,
                WorkoutTimerService.TimerType.SUPERSET_CAP,
                displayMillis = 4_800,
            )
        )
        runCurrent()
        assertEquals(
            "superset cap ticks must not reach the indicator",
            1,
            emissions.size,
        )

        source.value = source.value + (
            timedId to timerState(
                timedId,
                WorkoutTimerService.TimerType.TIMED_DURATION_SET,
                displayMillis = 9_800,
            )
        )
        runCurrent()
        assertEquals(2, emissions.size)
        assertEquals(9_800, emissions.last().getValue(timedId).displayMillis)

        source.value = source.value - timedId
        runCurrent()
        assertEquals(3, emissions.size)
        assertTrue(emissions.last().isEmpty())
    }

    private fun enduranceProgress(displayMillis: Int, startValue: Int = 45_000) =
        ExerciseIndicatorTimerProgress(
            timerKind = ExerciseIndicatorTimerKind.ENDURANCE,
            displayMillis = displayMillis,
            startValue = startValue,
        )

    @Test
    fun `endurance segment fills forward with elapsed time`() {
        val start = resolveExerciseIndicatorProgress(
            input(currentTimerKind = ExerciseIndicatorTimerKind.ENDURANCE, currentProgress = enduranceProgress(0))
        )
        val middle = resolveExerciseIndicatorProgress(
            input(currentTimerKind = ExerciseIndicatorTimerKind.ENDURANCE, currentProgress = enduranceProgress(22_500))
        )
        val end = resolveExerciseIndicatorProgress(
            input(currentTimerKind = ExerciseIndicatorTimerKind.ENDURANCE, currentProgress = enduranceProgress(45_000))
        )

        assertEquals(0f, start.baseProgress, 0.0001f)
        assertEquals(0.125f, middle.baseProgress, 0.0001f)
        assertEquals(0.25f, end.baseProgress, 0.0001f)
    }

    @Test
    fun `paused endurance timer keeps the segment fill of the running timer`() {
        fun uiState(isRunning: Boolean) = WorkoutTimerService.TimerUiState(
            setId = UUID.randomUUID(),
            timerType = WorkoutTimerService.TimerType.ENDURANCE_SET,
            displaySeconds = 12,
            displayMillis = 12_000,
            startValue = 45_000,
            isRunning = isRunning,
        )

        val running = indicatorTimerProgress(uiState(isRunning = true))
        val paused = indicatorTimerProgress(uiState(isRunning = false))

        assertEquals(
            running?.progressFractionOrNull()!!,
            paused?.progressFractionOrNull()!!,
            0.0001f,
        )
        val layer = resolveExerciseIndicatorProgress(
            input(currentTimerKind = ExerciseIndicatorTimerKind.ENDURANCE, currentProgress = paused)
        )
        assertEquals(0.0667f, layer.baseProgress, 0.0002f)
    }

    @Test
    fun `weighted effort sets are timer driven only with a positive time target`() {
        val timedWeighted = WeightedEffortSet(UUID.randomUUID(), timeInMillis = 45_000)
        assertEquals(
            ExerciseIndicatorTimerKind.ENDURANCE,
            exerciseIndicatorTimerKind(timedWeighted),
        )

        val distanceOnly = WeightedEffortSet(UUID.randomUUID())
        assertNull(exerciseIndicatorTimerKind(distanceOnly))
        assertEquals(
            ExerciseIndicatorTimerKind.ENDURANCE,
            exerciseIndicatorTimerKind(distanceOnly, fallbackStartValue = 30_000),
        )

        assertEquals(
            ExerciseIndicatorTimerKind.TIMED_DURATION,
            exerciseIndicatorTimerKind(
                TimedDurationSet(
                    UUID.randomUUID(),
                    timeInMillis = 60_000,
                    autoStart = false,
                    autoStop = true,
                )
            ),
        )
        assertEquals(
            ExerciseIndicatorTimerKind.ENDURANCE,
            exerciseIndicatorTimerKind(
                EnduranceSet(
                    UUID.randomUUID(),
                    timeInMillis = 45_000,
                    autoStart = false,
                    autoStop = true,
                )
            ),
        )
    }

    @Test
    fun `weighted effort count up timer maps elapsed time forward`() {
        val progress = indicatorTimerProgress(
            EnduranceSetData(
                startTimer = 45_000,
                endTimer = 22_500,
                autoStart = false,
                autoStop = true,
            )
        )

        assertEquals(ExerciseIndicatorTimerKind.ENDURANCE, progress?.timerKind)
        assertEquals(0.5f, progress?.progressFractionOrNull()!!, 0.0001f)
    }

    /**
     * Guards the production seam between [WorkoutTimerService] (the real per-set timed
     * countdown producer) and the exercise-indicator fraction. The pure mapping tests above
     * only exercise hand-built snapshots, so this drives the same [WorkoutTimerService] the
     * live set screen uses and checks the segment fill advances as remaining time falls.
     */
    @Test
    fun `real timed timer service advances the indicator segment fill`() = runTest {
        val setId = UUID.randomUUID()
        val state = WorkoutState.Set(
            exerciseId = UUID.randomUUID(),
            set = TimedDurationSet(
                id = setId,
                timeInMillis = 10_000,
                autoStart = false,
                autoStop = true,
            ),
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
        val service = WorkoutTimerService(
            viewModelScope = backgroundScope,
            isPaused = { false },
            monotonicNowMs = { testScheduler.currentTime },
        )
        service.registerTimer(
            state = state,
            callbacks = WorkoutTimerService.TimerCallbacks({}, {}, {}),
        )

        fun segmentFill(): Float? {
            val progress = indicatorTimerProgress(service.timerUiStates.value[setId])
                ?: return null
            return resolveExerciseIndicatorProgress(
                ExerciseIndicatorProgressInput(
                    completedCount = 0,
                    totalCount = 1,
                    isCurrentExercise = true,
                    currentSetTimerKind = ExerciseIndicatorTimerKind.TIMED_DURATION,
                    currentSetActive = true,
                    currentTimerProgress = progress,
                    currentSetCompleted = false,
                    hasSelectedTimerSet = false,
                    selectedTimerProgress = null,
                )
            ).baseProgress
        }

        advanceTimeBy(1_200)
        runCurrent()
        val early = segmentFill()
        advanceTimeBy(3_000)
        runCurrent()
        val later = segmentFill()

        assertNotNull("indicator progress must exist while the timer is registered", early)
        assertNotNull("indicator progress must exist while the timer is registered", later)
        assertTrue("early fill should match ~1s of 10s, was $early", early!! in 0.08f..0.16f)
        assertTrue(
            "segment must fill as the timed set runs: early=$early later=$later",
            later!! > early + 0.20f,
        )
    }

}
