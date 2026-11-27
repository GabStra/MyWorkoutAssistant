package com.gabstra.myworkoutassistant.shared.motion

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class MotionCaptureJsonTest {

    @Test
    fun `freeform run summary round trips and is absent in older configs`() {
        val summary = MotionCaptureRunSummary(totalDistanceMeters = 1000.0, durationMillis = 300_000)
        val config = MotionCaptureSensorConfig(freeform = true, runSummary = summary, freeformCaloriesKcal = 42)
        val restored = MotionCaptureJson.sensorConfigFromJson(MotionCaptureJson.sensorConfigToJson(config))
        assertEquals(summary, restored.runSummary)
        assertEquals(42, restored.freeformCaloriesKcal)
        assertEquals(300.0, restored.runSummary!!.averagePaceSecondsPerKilometer()!!, 0.001)
        assertNull(MotionCaptureJson.sensorConfigFromJson("{}").runSummary)
        assertNull(MotionCaptureJson.sensorConfigFromJson("{}").freeformCaloriesKcal)
        assertNull(MotionCaptureRunSummary(0.0, 300_000).averagePaceSecondsPerKilometer())
    }

    @Test
    fun `moving pace fields round trip and legacy summaries stay readable`() {
        val summary = MotionCaptureRunSummary(
            totalDistanceMeters = 1_000.0,
            durationMillis = 600_000L,
            movingDurationMillis = 400_000L,
            movementSource = MotionCaptureMovementSource.STEP_DETECTOR,
        )
        val config = MotionCaptureSensorConfig(freeform = true, runSummary = summary)
        val restored = MotionCaptureJson.sensorConfigFromJson(MotionCaptureJson.sensorConfigToJson(config))
        assertEquals(summary, restored.runSummary)
        assertEquals(400.0, restored.runSummary!!.movingPaceSecondsPerKilometer()!!, 0.001)

        // A record written before moving fields existed deserializes with nulls and keeps the old
        // average-pace meaning; it must not be silently relabelled as moving pace.
        val legacy = MotionCaptureJson.sensorConfigFromJson(
            """{"freeform":true,"runSummary":{"totalDistanceMeters":1000.0,"durationMillis":600000}}"""
        )
        assertNull(legacy.runSummary!!.movingDurationMillis)
        assertNull(legacy.runSummary!!.movementSource)
        assertNull(legacy.runSummary!!.movingPaceSecondsPerKilometer())
        assertEquals(600.0, legacy.runSummary!!.averagePaceSecondsPerKilometer()!!, 0.001)
    }

    @Test
    fun `sensor config round-trips with observed sensors`() {
        val config = MotionCaptureSensorConfig(
            sampleRateHz = 50,
            chunkSampleCount = 500,
            enabledSensors = listOf(MotionSensorType.ACCELEROMETER, MotionSensorType.HEART_RATE),
            observedSensors = listOf(MotionSensorType.ACCELEROMETER, MotionSensorType.HEART_RATE)
        )

        val parsed = MotionCaptureJson.sensorConfigFromJson(MotionCaptureJson.sensorConfigToJson(config))

        assertEquals(config, parsed)
    }

    @Test
    fun `sensor config written before observed sensors still parses`() {
        val legacyJson = "{\"sampleRateHz\":50,\"chunkSampleCount\":500," +
            "\"enabledSensors\":[\"ACCELEROMETER\",\"GYROSCOPE\",\"ROTATION_VECTOR\"]}"

        val parsed = MotionCaptureJson.sensorConfigFromJson(legacyJson)

        assertNull(parsed.observedSensors)
        assertEquals(
            listOf(MotionSensorType.ACCELEROMETER, MotionSensorType.GYROSCOPE, MotionSensorType.ROTATION_VECTOR),
            parsed.enabledSensors
        )
    }

    @Test
    fun `freeform flag round-trips and legacy configs parse as null`() {
        val freeform = MotionCaptureSensorConfig(freeform = true)
        assertEquals(freeform, MotionCaptureJson.sensorConfigFromJson(MotionCaptureJson.sensorConfigToJson(freeform)))

        val legacyJson = "{\"sampleRateHz\":50,\"chunkSampleCount\":500," +
            "\"enabledSensors\":[\"ACCELEROMETER\",\"GYROSCOPE\",\"ROTATION_VECTOR\"]}"
        assertNull(MotionCaptureJson.sensorConfigFromJson(legacyJson).freeform)
    }
}
