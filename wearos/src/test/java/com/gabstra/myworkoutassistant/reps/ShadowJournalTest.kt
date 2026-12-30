package com.gabstra.myworkoutassistant.reps

import com.gabstra.myworkoutassistant.shared.motion.MotionSensorSample
import com.gabstra.myworkoutassistant.shared.motion.MotionSensorType
import com.gabstra.myworkoutassistant.shared.motion.SHADOW_REPS_FILE
import java.nio.file.Files
import java.util.UUID
import kotlin.math.PI
import kotlin.math.sin
import org.junit.Assert.*
import org.junit.Test

class ShadowJournalTest {
    @Test
    fun confirmationIsNotAnInputAndOnlyEarlierWorkoutsCalibrate() {
        val root = Files.createTempDirectory("shadow-test").toFile()
        val profile = root.resolve("athlete")
        val session = root.resolve(UUID.randomUUID().toString())
        val journal = ShadowJournal(profile, session)
        val input = ShadowConfirmation(
            UUID.randomUUID(), UUID.randomUUID(), UUID.randomUUID(), UUID.randomUUID(),
            0u, 0u, 100000L, 130000L, false, null, 10
        )
        val window = ShadowWindow()
        repeat(1500) { i ->
            val t = input.start + i * 20L
            val v = sin(2 * PI * i / 150).toFloat()
            window.add(MotionSensorSample(MotionSensorType.LINEAR_ACCELERATION, t, t * 1000000, 3, v, 0f, 0f))
            window.add(MotionSensorSample(MotionSensorType.GYROSCOPE, t, t * 1000000, 3, v, 0f, 0f))
        }
        val samples = window.snapshot(input.start, input.end)
        journal.record(input, samples)
        val report = session.resolve(SHADOW_REPS_FILE)
        val initial = report.readLines().last().split(',')
        assertEquals("2", initial[0])
        assertEquals("LINEAR_ACCELERATION", initial[16])
        assertTrue(initial[12].toInt() in 9..11)
        // The synthetic reps are evenly paced three seconds apart.
        assertEquals(initial[11], initial[12])
        assertTrue(initial[21].toLong() in 24000L..34000L)
        assertTrue(initial[22].toInt() in -10..10)
        journal.record(input.copy(confirmed = 99), samples)
        assertEquals(2, report.readLines().size)
        val changed = report.readLines().last().split(',')
        assertEquals(initial[12], changed[12])
        assertEquals("", changed[10])
        assertEquals("99", changed[13])
        journal.record(input, samples)
        val next = input.copy(workout = UUID.randomUUID(), start = 140000, end = 170000)
        val second = root.resolve(UUID.randomUUID().toString())
        ShadowJournal(profile, second).record(next, emptyList())
        val missing = second.resolve(SHADOW_REPS_FILE).readLines().last().split(',')
        assertEquals("10", missing[10])
        assertEquals("", missing[12])
        assertEquals("coverage", missing[15])
        val third = root.resolve(UUID.randomUUID().toString())
        ShadowJournal(root.resolve("different"), third).record(next, emptyList())
        assertEquals("", third.resolve(SHADOW_REPS_FILE).readLines().last().split(',')[10])
    }

    @Test
    fun timingComparesLaterRepsWithEarlierOnes() {
        val strokes = listOf(0L, 2000, 4000, 6000, 8500, 11500, 14500)
        val timing = ShadowRepEstimator.timing(strokes)!!
        assertEquals(16750L, timing.workMs)
        assertEquals(50, timing.slowdownPercent)
        assertNull(ShadowRepEstimator.timing(strokes.take(4)))
    }
}
