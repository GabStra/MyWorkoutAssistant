package com.gabstra.myworkoutassistant.services

import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureJson
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureSensorConfig
import com.gabstra.myworkoutassistant.shared.motion.formatStopwatchRecord
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Test

class FreeformStopwatchTest {
    @Test
    fun recordsElapsedDifferencesInOrder() {
        val watch = FreeformStopwatch()
            .start(1_000L).start(5_000L).stop(3_500L)
            .stop(9_000L)
            .start(10_000L).stop(10_700L)

        assertFalse(watch.isRunning)
        assertEquals(listOf(2_500L, 700L), watch.recordsMillis)
        assertEquals(700L, watch.displayMillis(99_000L))
    }

    @Test
    fun runningTimeComesFromTheStartTimestamp() {
        val watch = FreeformStopwatch(recordsMillis = listOf(1L)).start(1_000L)

        assertEquals(3_600_000L, watch.displayMillis(3_601_000L))
    }

    @Test
    fun formatsTenthsAndHours() {
        assertEquals("00:00.0", formatStopwatchRecord(0L))
        assertEquals("01:23.4", formatStopwatchRecord(83_499L))
        assertEquals("1:00:05.0", formatStopwatchRecord(3_605_000L))
    }

    @Test
    fun recordsRoundTripAndOlderSessionsStillParse() {
        val config = MotionCaptureSensorConfig(freeform = true, stopwatchRecordsMillis = listOf(5L, 7L))

        assertEquals(config, MotionCaptureJson.sensorConfigFromJson(MotionCaptureJson.sensorConfigToJson(config)))
        val legacy = MotionCaptureJson.sensorConfigFromJson("""{"sampleRateHz":50,"freeform":true}""")
        assertNull(legacy.stopwatchRecordsMillis)
        assertEquals(true, legacy.freeform)
    }
}
