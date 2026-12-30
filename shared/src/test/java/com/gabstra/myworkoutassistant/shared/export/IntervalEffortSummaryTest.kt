package com.gabstra.myworkoutassistant.shared.export

import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.SetHistory
import com.gabstra.myworkoutassistant.shared.WorkoutHistory
import com.gabstra.myworkoutassistant.shared.WorkoutStore
import com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerHistorySample
import com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerTarget
import com.gabstra.myworkoutassistant.shared.setdata.TimedDurationSetData
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import java.time.LocalDateTime
import java.util.UUID
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class IntervalEffortSummaryTest {
    private val start = LocalDateTime.of(2026, 1, 1, 10, 0)
    private val exerciseId = UUID.randomUUID()
    private val setId = UUID.randomUUID()
    private val store = WorkoutStore(
        workouts = emptyList(), equipments = emptyList(), birthDateYear = 1990, weightKg = 70.0,
        progressionPercentageAmount = 2.5, measuredMaxHeartRate = 190, restingHeartRate = 50,
    )
    private val set = SetHistory(
        id = UUID.randomUUID(), exerciseId = exerciseId, setId = setId, order = 0u,
        startTime = start.plusSeconds(2), endTime = start.plusSeconds(6),
        setData = TimedDurationSetData(4000, 0, true, true), skipped = false,
    )

    private fun exercise(power: CyclingPowerTarget?) = Exercise(
        id = exerciseId, enabled = true, name = "Ride", notes = "", sets = emptyList(),
        exerciseType = ExerciseType.COUNTDOWN, minReps = 0, maxReps = 0,
        lowerBoundMaxHRPercent = null, upperBoundMaxHRPercent = null, equipmentId = null,
        bodyWeightPercentage = null, generateWarmUpSets = false, keepScreenOn = false,
        showCountDownTimer = false, cyclingPowerTarget = power,
    )

    private fun history(samples: List<CyclingPowerHistorySample>) = WorkoutHistory(
        id = UUID.randomUUID(), workoutId = UUID.randomUUID(), date = start.toLocalDate(),
        time = start.toLocalTime(), startTime = start, duration = 10,
        heartBeatRecords = listOf(90, 90, 120, 130, 0, 140, 180, 180), isDone = true,
        hasBeenSentToHealth = false, globalId = UUID.randomUUID(), cyclingPowerSamples = samples,
    )

    private fun sample(watts: Int, set: UUID = setId) = CyclingPowerHistorySample(
        epochTimeMs = 0, watts = watts, cadenceRpm = 80f, leftBalancePercent = null,
        exerciseId = exerciseId, setId = set,
    )

    @Test
    fun `reports only this interval against its power target`() {
        val history = history(listOf(sample(100), sample(160), sample(170), sample(999, UUID.randomUUID())))

        assertEquals(
            "HR avg 130 bpm (120-140) | power avg 143 W, 67% of readings in 150-180 W target, cadence 80 rpm",
            intervalEffortSummary(history, exercise(CyclingPowerTarget(150, 180)), set, store, 30, null),
        )
    }

    @Test
    fun `says when a target has no readings and skips sets with nothing to judge`() {
        assertEquals(
            "HR avg 130 bpm (120-140) | power target 150-180 W, no readings",
            intervalEffortSummary(history(emptyList()), exercise(CyclingPowerTarget(150, 180)), set, store, 30, null),
        )
        assertNull(intervalEffortSummary(history(emptyList()), exercise(null), set, store, 30, null))
    }
}
