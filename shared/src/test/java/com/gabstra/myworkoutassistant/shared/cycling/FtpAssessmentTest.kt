package com.gabstra.myworkoutassistant.shared.cycling

import com.gabstra.myworkoutassistant.shared.*
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.sets.TimedDurationSet
import org.junit.Assert.*
import org.junit.Test
import java.io.File
import java.time.*
import java.util.UUID

class FtpAssessmentTest {
    private val source = File("../workout_templates/FTP-20.json").readText()
    private val plan = fromJSONToWorkoutPlanPackage(source)
    private val workout = fromJSONToWorkoutPlanPackage(fromWorkoutPlanPackageToJSON(plan)).workouts.single()
    private val steps = workout.workoutComponents.filterIsInstance<Exercise>()
    private val effort = steps.single { it.ftpTest20Min }
    private val segment = UUID.randomUUID()
    private fun sample(second: Int, watts: Int, step: Exercise = effort) = CyclingPowerHistorySample(
        second * 1000L, watts, null, null, step.id, step.sets.single().id, segment, second * 1_000_000_000L
    )
    private val samples = (0 until 1200).map { sample(it, 220) }
    private fun history(rows: List<CyclingPowerHistorySample>) = WorkoutHistory(
        UUID.randomUUID(), workout.id, LocalDate.now(), LocalTime.NOON, LocalDateTime.now(), 3300,
        emptyList(), isDone = true, hasBeenSentToHealth = false, globalId = UUID.randomUUID(),
        cyclingPowerSamples = rows
    )

    @Test fun importAndRoundTripIsolateOnlyTheTest() {
        validateWorkoutStoreForRuntimeUse(WorkoutStore(
            workouts = listOf(workout), exerciseDefinitions = plan.exerciseDefinitions, equipments = plan.equipments,
            birthDateYear = 1990, weightKg = 70.0, progressionPercentageAmount = 2.5,
        ))
        assertTrue(workout.cyclingPowerEnabled)
        assertTrue(steps.all { it.hasPowerIndicator(true, true, 200) && !it.hasPowerIndicator(true, false, 200) })
        assertTrue(steps.all { !it.shortCue.isNullOrBlank() && it.shortCue!!.length <= 26 })
        assertTrue(steps.all { !it.sets.single().note.isNullOrBlank() })
        assertEquals(listOf(60, 300, 600, 900, 1140), effort.timedCues.map { it.elapsedSeconds })
        steps.forEach { step ->
            val duration = (step.sets.single() as TimedDurationSet).timeInMillis
            assertTrue(step.timedCues.isNotEmpty())
            assertTrue(step.timedCues.all { it.text.isNotBlank() && it.elapsedSeconds * 1000 in 0 until duration })
            assertTrue(step.timedCues.zipWithNext().all { (a, b) -> a.elapsedSeconds < b.elapsedSeconds })
        }
        assertEquals(steps[3], effort)
        assertEquals(listOf(15, 5, 10, 20, 5), steps.map { (it.sets.single() as TimedDurationSet).timeInMillis / 60000 })
        val result = workout.ftpAssessment(history(listOf(sample(0, 900, steps.first())) + samples))
        assertEquals(209, result?.ftpWatts)
        assertNull(workout.copy(workoutComponents = steps.map { it.copy(ftpTest20Min = false) }).ftpAssessment(history(samples)))
    }

    @Test fun libraryBikeWithCountdownSetStillProducesFtp() {
        fun linked(type: ExerciseType) = workout.copy(workoutComponents = steps.map {
            it.copy(exerciseType = type)
        })
        val ride = linked(ExerciseType.COUNTUP)
        val rows = samples.take(1199)
        assertEquals(209, ride.ftpAssessment(history(rows))?.ftpWatts)
        assertNull(ride.ftpAssessment(history(rows.take(1197)))?.ftpWatts)
        assertNull(linked(ExerciseType.RUNNING).ftpAssessment(history(rows))?.ftpWatts)
        val short = (effort.sets.single() as TimedDurationSet).copy(timeInMillis = 600_000)
        assertNull(ride.copy(workoutComponents = listOf(effort.copy(
            exerciseType = ExerciseType.COUNTUP, sets = listOf(short)
        ))).ftpAssessment(history(rows))?.ftpWatts)
    }

    @Test fun personalFtpAndSharedTargetsRoundTripWithoutLeakingProfiles() {
        val step = steps.first().copy(cyclingFtpEnabled = true, cyclingFtpTarget = CyclingFtpTarget(60, 80))
        val store = WorkoutStore(
            workouts = listOf(workout.copy(workoutComponents = listOf(step))),
            exerciseDefinitions = plan.exerciseDefinitions, equipments = plan.equipments,
            birthDateYear = 1990, weightKg = 70.0, progressionPercentageAmount = 2.5,
            cyclingFtpWatts = 200,
        )
        val restored = fromJSONToWorkoutStore(fromWorkoutStoreToJSON(store))
        assertEquals(200, restored.cyclingFtpWatts)
        assertNull(restored.sharedContentOnly().cyclingFtpWatts)
        assertEquals(210, restored.sharedContentOnly().mergedWithPersonalSettingsOf(
            store.copy(cyclingFtpWatts = 210).personalSettingsOnly()).cyclingFtpWatts)
        val exercise = restored.workouts.single().workoutComponents.single() as Exercise
        assertTrue(exercise.hasPowerIndicator(true, true, 200))
        assertFalse(exercise.hasPowerIndicator(false, true, 200))
        assertFalse(exercise.hasPowerIndicator(true, false, 200))
        assertFalse(exercise.copy(exerciseType = ExerciseType.RUNNING).hasPowerIndicator(true, true, 200))
        assertFalse(steps.first().copy(cyclingFtpEnabled = false).hasPowerIndicator(true, true, 200))
        for (missing in listOf(null, 0, -1)) {
            assertFalse(effort.hasPowerIndicator(true, true, missing))
            assertFalse(exercise.hasPowerIndicator(true, true, missing))
        }
        assertTrue(effort.hasPowerIndicator(true, true, 200))
        assertEquals(CyclingPowerTarget(120, 160), exercise.resolvedPowerTarget(200))
        assertEquals(CyclingPowerTarget(150, 200), exercise.resolvedPowerTarget(250))
        assertNull(exercise.resolvedPowerTarget(null))
        assertEquals(CyclingPowerTarget(15, 50), CyclingFtpTarget(29, 100).toWatts(50))
        assertEquals(110, ftpPercent(220, 200))
        assertNull(ftpPercent(200, 0))
        assertNull(ftpPercent(200, null))
        assertTrue(runCatching { CyclingFtpTarget(70, 101) }.isFailure)
        assertTrue(runCatching { CyclingFtpTarget(80, 60) }.isFailure)
    }

    @Test fun latestValidAssessmentIsFallbackOnly() {
        val store = WorkoutStore(
            workouts = listOf(workout), birthDateYear = 1990, weightKg = 70.0, progressionPercentageAmount = 2.5,
        )
        val recent = history(samples)
        val older = history(samples.map { it.copy(watts = 100) }).copy(startTime = recent.startTime.minusDays(1))
        val broken = history(emptyList()).copy(startTime = recent.startTime.plusDays(1))
        val rows = listOf(older, broken, recent)
        assertEquals(209, store.effectiveCyclingFtpWatts(rows))
        assertEquals(220, store.copy(cyclingFtpWatts = 220).effectiveCyclingFtpWatts(rows))
        assertNull(store.effectiveCyclingFtpWatts(listOf(broken)))
    }

    @Test fun timeWeightsCoastingAndRejectsSignalLossOrInterruptions() {
        val irregular = (0 until 1200 step 4).flatMap { listOf(sample(it, 0), sample(it + 1, 200)) } + sample(1200, 0)
        assertEquals(143, workout.ftpAssessment(history(irregular))?.ftpWatts)
        for (invalid in listOf(emptyList(), samples.drop(10), samples.filterIndexed { i, _ -> i !in 50..60 },
            samples.dropLast(1) + samples.last().copy(segmentId = UUID.randomUUID()))) {
            assertNull(workout.ftpAssessment(history(invalid))!!.ftpWatts)
        }
    }
}
