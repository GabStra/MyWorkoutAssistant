package com.gabstra.myworkoutassistant.insights

import org.junit.Assert.assertNull
import com.gabstra.myworkoutassistant.shared.WorkoutStore
import com.gabstra.myworkoutassistant.shared.WorkoutHistory
import com.gabstra.myworkoutassistant.shared.WorkoutHistoryOrigin
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalDate
import java.time.LocalTime
import java.util.UUID

class WorkoutSessionFactsBuilderTest {

    private fun history(
        heartBeats: List<Int>,
        durationSeconds: Int,
        workoutId: UUID = UUID.randomUUID(),
        durationKnown: Boolean = true,
        origin: WorkoutHistoryOrigin = WorkoutHistoryOrigin.RECORDED,
    ) = WorkoutHistory(
        id = UUID.randomUUID(),
        workoutId = workoutId,
        date = LocalDate.of(2026, 10, 9),
        time = LocalTime.of(10, 0),
        startTime = LocalDate.of(2026, 10, 9).atTime(10, 0),
        duration = durationSeconds,
        heartBeatRecords = heartBeats,
        isDone = true,
        hasBeenSentToHealth = false,
        globalId = UUID.randomUUID(),
        origin = origin,
        durationKnown = durationKnown,
    )

    @Test
    fun `builds duration average peak drift zone and next-session zone target`() {
        val heartRates = List(20) { sample -> if (sample < 10) 120 else 130 }
        val facts = WorkoutSessionFactsBuilder.build(
            workoutHistory = history(heartRates, durationSeconds = 3150),
            previousSessionsNewestFirst = emptyList(),
            targetBoundsPercentMaxHr = 60f to 70f,
            userAge = 30,
            measuredMaxHeartRate = null,
            restingHeartRate = null,
        )

        val text = facts.lines.joinToString("\n")
        assertTrue(text.contains("FACT Session duration: 52:30 (53 minutes)"))
        assertTrue(text.contains("FACT Average heart rate: 125 bpm; peak 130 bpm"))
        assertTrue(text.contains("FACT Heart-rate drift: the second half averaged +10 bpm versus the first half"))
        assertTrue(Regex("""FACT Whole-session time in target zone: \d+% of HR samples inside 60-70% of heart-rate reserve \(\d+-\d+ bpm\)""").containsMatchIn(text))
        assertTrue(text.contains("FACT Next-session target: stay within the configured"))
        assertTrue(facts.nextSessionTargetBullet.orEmpty().contains("zone; compare heart rate only at a similar workload."))
        assertFalse(facts.nextSessionTargetBullet.orEmpty().contains("mwa:"))
        assertTrue(
            facts.displayNextSessionTargetBullet.orEmpty()
                .contains("<!--mwa:app-next-session-target-hr-zone:")
        )
        assertTrue(facts.displayNextSessionTargetBullet.orEmpty().contains("+bpm-->"))
        assertFalse(text.contains("target check"))
        assertFalse(text.contains("versus recent sessions"))
    }

    @Test
    fun `builds trend and drift comparison against recent sessions`() {
        val sameWorkoutId = UUID.randomUUID()
        val facts = WorkoutSessionFactsBuilder.build(
            workoutHistory = history(List(20) { sample -> if (sample < 10) 125 else 135 }, durationSeconds = 3150, workoutId = sameWorkoutId),
            previousSessionsNewestFirst = listOf(
                history(List(10) { 140 }, durationSeconds = 3000, workoutId = sameWorkoutId),
                history(List(10) { 140 }, durationSeconds = 3060, workoutId = sameWorkoutId),
            ),
            targetBoundsPercentMaxHr = null,
            userAge = 30,
            measuredMaxHeartRate = null,
            restingHeartRate = null,
        )

        val text = facts.lines.joinToString("\n")
        assertTrue(text.contains("FACT Session duration versus recent sessions of this workout: 53 minutes versus 51 minutes typical"))
        assertTrue(text.contains("FACT Trend over the last 2 sessions of this workout: average HR is 10 bpm below the recent 140 bpm average"))
        assertTrue(text.contains("FACT HR drift this session: +10 bpm versus your typical +0 bpm on this workout"))
        assertFalse(text.contains("Previous-session target check"))
        assertFalse(text.contains("Next-session target"))
    }

    @Test
    fun `reports higher HR without inventing a target verdict`() {
        val sameWorkoutId = UUID.randomUUID()
        val facts = WorkoutSessionFactsBuilder.build(
            workoutHistory = history(List(10) { 150 }, durationSeconds = 2400, workoutId = sameWorkoutId),
            previousSessionsNewestFirst = listOf(
                history(List(10) { 130 }, durationSeconds = 3150, workoutId = sameWorkoutId),
            ),
            targetBoundsPercentMaxHr = null,
            userAge = 30,
            measuredMaxHeartRate = null,
            restingHeartRate = null,
        )

        val text = facts.lines.joinToString("\n")
        assertTrue(text.contains("average HR is 20 bpm above the recent 130 bpm average"))
        assertFalse(text.contains("target not met"))
        assertFalse(text.contains("Next-session target"))
        assertEquals(null, facts.nextSessionTargetBullet)
    }

    @Test
    fun `skips heart rate facts when no heart rate was recorded`() {
        val facts = WorkoutSessionFactsBuilder.build(
            workoutHistory = history(emptyList(), durationSeconds = 1800),
            previousSessionsNewestFirst = emptyList(),
            targetBoundsPercentMaxHr = 60f to 70f,
            userAge = 30,
            measuredMaxHeartRate = null,
            restingHeartRate = null,
        )

        assertEquals(
            "FACT Session duration: 30:00 (30 minutes)",
            facts.lines.single(),
        )
    }

    @Test
    fun `unknown imported duration is not reported or averaged as a measured value`() {
        val sameWorkoutId = UUID.randomUUID()
        val facts = WorkoutSessionFactsBuilder.build(
            workoutHistory = history(
                heartBeats = List(10) { 140 },
                durationSeconds = 0,
                workoutId = sameWorkoutId,
                durationKnown = false,
                origin = WorkoutHistoryOrigin.USER_IMPORTED,
            ),
            previousSessionsNewestFirst = listOf(
                history(List(10) { 140 }, durationSeconds = 0, workoutId = sameWorkoutId, durationKnown = false),
                history(List(10) { 140 }, durationSeconds = 3000, workoutId = sameWorkoutId),
            ),
            targetBoundsPercentMaxHr = null,
            userAge = 30,
            measuredMaxHeartRate = null,
            restingHeartRate = null,
        )

        val text = facts.lines.joinToString("\n")
        assertFalse(text.contains("FACT Session duration:"))
        assertFalse(text.contains("versus recent sessions"))
        assertTrue(text.contains("FACT Average heart rate: 140 bpm"))
        assertTrue(text.contains("user-reported/imported history"))
    }

    @Test
    fun `prompt block is empty without facts and prefixed when present`() {
        assertEquals("", WorkoutSessionFacts(emptyList()).asPromptBlock())
        val block = WorkoutSessionFacts(listOf("FACT Session duration: 30:00 (30 minutes)")).asPromptBlock()
        assertTrue(block.startsWith("\n\nPrecomputed session facts"))
        assertTrue(block.contains("FACT Session duration: 30:00 (30 minutes)"))
    }

    @Test
    fun athleteProfileFact_listsOnlyValuesThatAreSet() {
        val store = WorkoutStore(
            birthDateYear = 1995,
            weightKg = 65.5,
            progressionPercentageAmount = 0.0,
            restingHeartRate = 50,
        )

        assertEquals(
            "FACT Athlete profile (current): age 31 years, body weight 65.5 kg, resting heart rate 50 bpm",
            athleteProfileFact(store, LocalDate.of(2026, 12, 30)),
        )
        assertNull(athleteProfileFact(store.copy(birthDateYear = 0, weightKg = 0.0, restingHeartRate = null), LocalDate.of(2026, 12, 30)))
    }

    @Test
    fun `leaves drift out of an interval workout`() {
        val heartRates = List(20) { sample -> if (sample < 10) 120 else 130 }
        val facts = WorkoutSessionFactsBuilder.build(
            workoutHistory = history(heartRates, durationSeconds = 3150),
            previousSessionsNewestFirst = listOf(history(heartRates, durationSeconds = 3150)),
            targetBoundsPercentMaxHr = null,
            userAge = 30,
            measuredMaxHeartRate = null,
            restingHeartRate = null,
            intervalWorkout = true,
        )

        assertFalse(facts.lines.joinToString("\n").contains("drift", ignoreCase = true))
    }
}
