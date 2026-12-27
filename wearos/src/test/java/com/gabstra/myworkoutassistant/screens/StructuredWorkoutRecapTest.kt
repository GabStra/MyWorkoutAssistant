package com.gabstra.myworkoutassistant.screens

import com.gabstra.myworkoutassistant.shared.workout.recap.buildStructuredWorkoutRecap
import com.gabstra.myworkoutassistant.shared.workout.recap.formatRecapElapsedSeconds
import com.gabstra.myworkoutassistant.shared.workout.recap.formatRecapDistance
import com.gabstra.myworkoutassistant.shared.workout.recap.formatRecapDistanceValue
import com.gabstra.myworkoutassistant.shared.WorkoutHistory
import com.gabstra.myworkoutassistant.shared.running.DistanceUnit
import com.gabstra.myworkoutassistant.shared.running.RunningResult
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.LocalTime
import java.util.Locale
import java.util.UUID

class StructuredWorkoutRecapTest {

    private val start = LocalDateTime.of(2026, 11, 20, 18, 0, 0)

    private fun history(
        durationSeconds: Int = 1_800,
        durationKnown: Boolean = true,
        heartBeatRecords: List<Int> = emptyList(),
        runningResults: List<RunningResult> = emptyList(),
        startTime: LocalDateTime = start,
        startTimeKnown: Boolean = true,
    ) = WorkoutHistory(
        id = UUID.randomUUID(),
        workoutId = UUID.randomUUID(),
        date = LocalDate.of(2026, 11, 20),
        time = LocalTime.of(18, 30),
        startTime = startTime,
        duration = durationSeconds,
        heartBeatRecords = heartBeatRecords,
        isDone = true,
        hasBeenSentToHealth = false,
        globalId = UUID.randomUUID(),
        runningResults = runningResults,
        startTimeKnown = startTimeKnown,
        durationKnown = durationKnown,
    )

    private fun running(exerciseId: String, distanceMeters: Double?) =
        RunningResult(
            exerciseId = exerciseId,
            elapsedTimeMillis = 600_000L,
            distanceMeters = distanceMeters,
            averagePaceSecondsPerKilometer = null,
            averageHeartRateBpm = null,
            minHeartRateBpm = null,
            maxHeartRateBpm = null,
        )

    @Test
    fun recapUsesPersistedDurationAndAllStoredStats() {
        val recap = buildStructuredWorkoutRecap(
            history = history(
                durationSeconds = 3_134,
                heartBeatRecords = listOf(110, 130, 140),
                runningResults = listOf(
                    running("a", 2_500.0),
                    running("b", 1_820.0),
                ),
            ),
            startWorkoutTime = start,
            weightKg = 75.0,
            ageYears = 30,
            female = false,
            now = start.plusHours(5),
        )

        assertEquals(3_134, recap.elapsedSeconds)
        assertEquals(127, recap.averageHeartRateBpm) // (110+130+140)/3 = 126.7 -> 127
        assertEquals(4_320.0, recap.totalDistanceMeters!!, 0.001)
        assertTrue("heart-rate driven estimate must be positive", (recap.estimatedKcal ?: 0) > 0)
    }

    @Test
    fun recapUsesVo2MaxAndHeartRateProfileWhenAvailable() {
        val recap = buildStructuredWorkoutRecap(
            history = history(heartBeatRecords = listOf(130)),
            startWorkoutTime = start,
            weightKg = 75.0,
            ageYears = 30,
            female = false,
            vo2MaxMlKgMin = 45.0,
            measuredMaxHeartRate = 190,
            restingHeartRate = 60,
        )

        // 30 minutes of active energy at 70/130 heart-rate reserve.
        assertEquals(254, recap.estimatedKcal)
    }

    @Test
    fun missingHeartRateSuppressesCaloriesAndHeartRateStats() {
        val recap = buildStructuredWorkoutRecap(
            history = history(heartBeatRecords = emptyList()),
            startWorkoutTime = start,
            weightKg = 75.0,
            ageYears = 30,
            now = start.plusMinutes(30),
        )

        assertNull(recap.averageHeartRateBpm)
        assertNull(recap.estimatedKcal)
        assertNull(recap.totalDistanceMeters)
        assertEquals(1_800, recap.elapsedSeconds)
    }

    @Test
    fun nonPositiveHeartRateSamplesAreIgnored() {
        val recap = buildStructuredWorkoutRecap(
            history = history(heartBeatRecords = listOf(0, -1)),
            startWorkoutTime = start,
            weightKg = 75.0,
            ageYears = 30,
            now = start.plusMinutes(30),
        )

        assertNull(recap.averageHeartRateBpm)
        assertNull(recap.estimatedKcal)
    }

    @Test
    fun unknownDurationFallsBackToWallClockBetweenStartAndEnd() {
        val recap = buildStructuredWorkoutRecap(
            history = history(durationSeconds = 0, durationKnown = false),
            startWorkoutTime = start,
            weightKg = 75.0,
            ageYears = 30,
            now = start.plusMinutes(42).plusSeconds(10),
        )

        assertEquals(2_530, recap.elapsedSeconds)
    }

    @Test
    fun nullHistoryStillReportsElapsedAndNoInventedStats() {
        val recap = buildStructuredWorkoutRecap(
            history = null,
            startWorkoutTime = start,
            weightKg = 75.0,
            ageYears = 30,
            now = start.plusMinutes(55),
        )

        assertEquals(3_300, recap.elapsedSeconds)
        assertNull(recap.estimatedKcal)
        assertNull(recap.totalDistanceMeters)
        assertNull(recap.averageHeartRateBpm)
    }

    @Test
    fun unusableProfileSuppressesCalories() {
        val recap = buildStructuredWorkoutRecap(
            history = history(heartBeatRecords = listOf(120, 140)),
            startWorkoutTime = start,
            weightKg = 0.0,
            ageYears = 30,
            now = start.plusMinutes(30),
        )

        assertEquals(130, recap.averageHeartRateBpm)
        assertNull(recap.estimatedKcal)
    }

    @Test
    fun runningSetsWithoutRecordedDistanceOmitDistanceStat() {
        val recap = buildStructuredWorkoutRecap(
            history = history(runningResults = listOf(running("a", null), running("b", 0.0))),
            startWorkoutTime = start,
            weightKg = 75.0,
            ageYears = 30,
            now = start.plusMinutes(30),
        )

        assertNull(recap.totalDistanceMeters)
    }

    @Test
    fun elapsedFormattingSwitchesAtOneHour() {
        assertEquals("59:59", formatRecapElapsedSeconds(3_599, Locale.US))
        assertEquals("1:00:00", formatRecapElapsedSeconds(3_600, Locale.US))
        assertEquals("1:01:01", formatRecapElapsedSeconds(3_661, Locale.US))
        assertEquals("00:00", formatRecapElapsedSeconds(-5, Locale.US))
    }

    @Test
    fun distanceFormattingHonoursProfileUnit() {
        assertEquals("4.32 km", formatRecapDistance(4_320.0, DistanceUnit.KILOMETERS, Locale.US))
        assertEquals("2.68 mi", formatRecapDistance(4_320.0, DistanceUnit.MILES, Locale.US))
        assertEquals("4.32", formatRecapDistanceValue(4_320.0, DistanceUnit.KILOMETERS, Locale.US))
        assertEquals("2.68", formatRecapDistanceValue(4_320.0, DistanceUnit.MILES, Locale.US))
    }

}
