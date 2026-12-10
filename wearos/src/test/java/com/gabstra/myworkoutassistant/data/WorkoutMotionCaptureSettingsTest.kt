package com.gabstra.myworkoutassistant.data

import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureSampleRate
import org.junit.Assert.assertEquals
import org.junit.Test
import java.time.LocalDateTime
import java.util.UUID

class WorkoutMotionCaptureSettingsTest {
    @Test
    fun sessionIdentityDistinguishesRepeatedWorkoutButNotPauseOrLateStart() {
        val workout = UUID.randomUUID()
        val start = LocalDateTime.of(2026, 1, 1, 10, 0)
        assertEquals(false, isDifferentMotionCaptureSession(workout, start, workout, start))
        assertEquals(false, isDifferentMotionCaptureSession(workout, null, workout, start))
        assertEquals(true, isDifferentMotionCaptureSession(workout, start, workout, start.plusHours(1)))
        assertEquals(true, isDifferentMotionCaptureSession(workout, start, UUID.randomUUID(), start))
    }

    @Test
    fun profileAndSessionRateChoicesDoNotDisableCapture() {
        val low = MotionCaptureSampleRate.HZ_25
        val high = MotionCaptureSampleRate.HZ_50
        assertEquals(true to low, resolveWorkoutMotionCapture(false, null, high, low))
        assertEquals(true to high, resolveWorkoutMotionCapture(true, null, high, low))
        assertEquals(false to low, resolveWorkoutMotionCapture(true, false, null, low))
        assertEquals(false to high, resolveWorkoutMotionCapture(false, null, null, low, false, high))
        assertEquals(true to low, resolveWorkoutMotionCapture(true, true, low, high, false, high))
        assertEquals(true to high, resolveWorkoutMotionCapture(false, null, null, low, true, high))
        assertEquals(true to low, resolveWorkoutMotionCapture(false, null, null, low, true, null))
    }
}
