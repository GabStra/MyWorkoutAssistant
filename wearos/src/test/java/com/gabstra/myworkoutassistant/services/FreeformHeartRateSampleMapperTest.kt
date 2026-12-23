package com.gabstra.myworkoutassistant.services

import com.gabstra.myworkoutassistant.data.FreeformHeartRateSource
import com.gabstra.myworkoutassistant.repository.MeasureMessageSensor
import com.gabstra.myworkoutassistant.shared.motion.MotionSampleSource
import com.gabstra.myworkoutassistant.shared.motion.MotionSensorType
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class FreeformHeartRateSampleMapperTest {

    @Test
    fun `standard sensor reading uses the callback time base and stores bpm in x`() {
        val sample = FreeformHeartRateSampleMapper.toSample(
            sample = MeasureMessageSensor.MeasureData(bpm = 72),
            source = FreeformHeartRateSource.WATCH_SENSOR,
            arrivalEpochMs = 1_700_000_010_000L,
            arrivalElapsedNanos = 15_000_000_000L,
            previousElapsedNanos = null,
        )

        assertEquals(MotionSensorType.HEART_RATE, sample?.sensorType)
        assertEquals(1_700_000_010_000L, sample?.epochTimeMs)
        assertEquals(15_000_000_000L, sample?.elapsedRealtimeNanos)
        assertEquals(72f, sample?.x)
        assertEquals(MotionSampleSource.WATCH_SENSOR, sample?.source)
    }

    @Test
    fun `implausible bpm is dropped`() {
        assertNull(
            FreeformHeartRateSampleMapper.toSample(
                sample = MeasureMessageSensor.MeasureData(bpm = 0),
                source = FreeformHeartRateSource.WATCH_SENSOR,
                    arrivalEpochMs = 1L,
                arrivalElapsedNanos = 2L,
                previousElapsedNanos = null,
            )
        )
    }

    @Test
    fun `duplicate and out of order clocks are dropped`() {
        listOf(6_000_000_000L, 7_000_000_000L).forEach { previous ->
            assertNull(
                FreeformHeartRateSampleMapper.toSample(
                    sample = MeasureMessageSensor.MeasureData(bpm = 72),
                    source = FreeformHeartRateSource.WATCH_SENSOR,
                    arrivalEpochMs = 1L,
                    arrivalElapsedNanos = 6_000_000_000L,
                    previousElapsedNanos = previous,
                )
            )
        }
    }
}
