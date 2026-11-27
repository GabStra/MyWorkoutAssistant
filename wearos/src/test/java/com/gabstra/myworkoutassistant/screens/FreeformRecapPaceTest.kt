package com.gabstra.myworkoutassistant.screens

import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureMovementSource
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureRunSummary
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** Pins the saved-recap fallback contract so legacy records are never relabelled. */
class FreeformRecapPaceTest {

    @Test
    fun `no summary hides the pace block`() {
        assertNull(resolveFreeformRecapPace(null))
    }

    @Test
    fun `legacy summary keeps total-duration average pace`() {
        val pace = resolveFreeformRecapPace(
            MotionCaptureRunSummary(totalDistanceMeters = 1_000.0, durationMillis = 600_000L)
        )!!
        assertEquals(600_000L, pace.durationMillis)
        assertFalse(pace.isMovingPace)
    }

    @Test
    fun `new summary uses confirmed movement time and moving label`() {
        val pace = resolveFreeformRecapPace(
            MotionCaptureRunSummary(
                totalDistanceMeters = 1_000.0,
                durationMillis = 600_000L,
                movingDurationMillis = 400_000L,
                movementSource = MotionCaptureMovementSource.STEP_DETECTOR,
            )
        )!!
        assertEquals(400_000L, pace.durationMillis)
        assertTrue(pace.isMovingPace)
    }

    @Test
    fun `unavailable step source shows moving pace as unknown`() {
        val pace = resolveFreeformRecapPace(
            MotionCaptureRunSummary(
                totalDistanceMeters = 1_000.0,
                durationMillis = 600_000L,
                movingDurationMillis = null,
                movementSource = MotionCaptureMovementSource.UNAVAILABLE,
            )
        )!!
        assertEquals(0L, pace.durationMillis)
        assertTrue(pace.isMovingPace)
    }

    @Test
    fun `moving pace uses the distance sampled over the movement intervals`() {
        val summary = MotionCaptureRunSummary(
            totalDistanceMeters = 1_040.0,
            durationMillis = 390_000L,
            movingDurationMillis = 300_000L,
            movementSource = MotionCaptureMovementSource.STEP_DETECTOR,
            movingDistanceMeters = 1_000.0,
        )
        // 300,000 ms over 1,000 m is exactly 5:00/km; using the drift-inflated 1,040 m would
        // report about 4:48/km.
        assertEquals(300.0, summary.movingPaceSecondsPerKilometer()!!, 0.001)
    }

    @Test
    fun `legacy moving summary without paired distance keeps its total-distance numerator`() {
        val summary = MotionCaptureRunSummary(
            totalDistanceMeters = 1_000.0,
            durationMillis = 600_000L,
            movingDurationMillis = 300_000L,
            movementSource = MotionCaptureMovementSource.STEP_DETECTOR,
        )
        assertEquals(300.0, summary.movingPaceSecondsPerKilometer()!!, 0.001)
    }

    @Test
    fun `measured zero movement time stays a moving-pace unavailable value`() {
        val pace = resolveFreeformRecapPace(
            MotionCaptureRunSummary(
                totalDistanceMeters = 1_000.0,
                durationMillis = 600_000L,
                movingDurationMillis = 0L,
                movementSource = MotionCaptureMovementSource.STEP_DETECTOR,
            )
        )!!
        assertEquals(0L, pace.durationMillis)
        assertTrue(pace.isMovingPace)
    }
}
