package com.gabstra.myworkoutassistant.shared.motion

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.util.UUID

class MotionCaptureSessionPresentationTest {
    @Test
    fun `freeform flag is read from the captured session configuration`() {
        val freeform = entity(MotionCaptureSensorConfig(freeform = true))
        val workout = entity(MotionCaptureSensorConfig(freeform = false))
        val legacy = entity(MotionCaptureSensorConfig(freeform = null))
        val invalid = freeform.copy(sensorConfigJson = "not-json")

        assertTrue(freeform.isFreeformSession())
        assertFalse(workout.isFreeformSession())
        assertFalse(legacy.isFreeformSession())
        assertFalse(invalid.isFreeformSession())
    }

    private fun entity(config: MotionCaptureSensorConfig) = MotionCaptureSessionEntity(
        id = UUID.randomUUID(),
        workoutId = UUID.randomUUID(),
        workoutHistoryId = null,
        status = MotionCaptureSessionStatus.COMPLETED.name,
        startedAtEpochMs = 1_000L,
        endedAtEpochMs = 2_000L,
        deviceManufacturer = "Google",
        deviceModel = "Pixel Watch",
        deviceName = "watch",
        appVersion = "1.0",
        sessionDirectoryName = UUID.randomUUID().toString(),
        sensorConfigJson = MotionCaptureJson.sensorConfigToJson(config),
        exerciseCandidatesJson = "[]"
    )
}
