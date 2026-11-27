package com.gabstra.myworkoutassistant.services

import com.gabstra.myworkoutassistant.data.FreeformHeartRateSource
import com.gabstra.myworkoutassistant.repository.MeasureMessageSensor
import com.gabstra.myworkoutassistant.shared.motion.MotionSampleSource
import com.gabstra.myworkoutassistant.shared.motion.MotionSensorType
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class FreeformHeartRateSampleMapperTest {

    private val timeBase = HeartRateTimeBase(
        epochAtAnchorMs = 1_700_000_000_000L,
        elapsedAtAnchorNanos = 5_000_000_000L,
    )

    @Test
    fun `standard sensor reading uses the callback time base and stores bpm in x`() {
        val sample = FreeformHeartRateSampleMapper.toSample(
            sample = MeasureMessageSensor.MeasureData(bpm = 72),
            source = FreeformHeartRateSource.WATCH_SENSOR,
            timeBase = timeBase,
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
    fun `samsung epoch timestamp is converted to elapsed realtime`() {
        val sample = FreeformHeartRateSampleMapper.toSample(
            sample = MeasureMessageSensor.MeasureData(
                bpm = 88,
                heartRateStatus = -1,
                timestampMs = 1_700_000_002_000L,
            ),
            source = FreeformHeartRateSource.SAMSUNG_HEALTH,
            timeBase = timeBase,
            arrivalEpochMs = 9_999_999_999_999L,
            arrivalElapsedNanos = 99_999_999_999L,
            previousElapsedNanos = null,
        )

        assertEquals(1_700_000_002_000L, sample?.epochTimeMs)
        assertEquals(7_000_000_000L, sample?.elapsedRealtimeNanos)
        assertEquals(-1, sample?.accuracy)
        assertEquals(88f, sample?.x)
        assertEquals(MotionSampleSource.SAMSUNG_HEALTH, sample?.source)
    }

    @Test
    fun `unusable quality and implausible bpm are dropped`() {
        assertNull(
            FreeformHeartRateSampleMapper.toSample(
                sample = MeasureMessageSensor.MeasureData(
                    bpm = 72,
                    heartRateStatus = -2,
                ),
                source = FreeformHeartRateSource.WATCH_SENSOR,
                timeBase = timeBase,
                arrivalEpochMs = 1L,
                arrivalElapsedNanos = 2L,
                previousElapsedNanos = null,
            )
        )
        assertNull(
            FreeformHeartRateSampleMapper.toSample(
                sample = MeasureMessageSensor.MeasureData(bpm = 0),
                source = FreeformHeartRateSource.WATCH_SENSOR,
                timeBase = timeBase,
                arrivalEpochMs = 1L,
                arrivalElapsedNanos = 2L,
                previousElapsedNanos = null,
            )
        )
    }

    @Test
    fun `duplicate and out of order clocks are dropped`() {
        val duplicate = FreeformHeartRateSampleMapper.toSample(
            sample = MeasureMessageSensor.MeasureData(
                bpm = 72,
                timestampMs = 1_700_000_001_000L,
            ),
            source = FreeformHeartRateSource.SAMSUNG_HEALTH,
            timeBase = timeBase,
            arrivalEpochMs = 1L,
            arrivalElapsedNanos = 2L,
            previousElapsedNanos = 6_000_000_000L,
        )
        val older = FreeformHeartRateSampleMapper.toSample(
            sample = MeasureMessageSensor.MeasureData(
                bpm = 72,
                timestampMs = 1_700_000_001_000L,
            ),
            source = FreeformHeartRateSource.SAMSUNG_HEALTH,
            timeBase = timeBase,
            arrivalEpochMs = 1L,
            arrivalElapsedNanos = 2L,
            previousElapsedNanos = 7_000_000_000L,
        )

        assertNull(duplicate)
        assertNull(older)
    }

    @Test
    fun `samsung epoch before the anchor clamps to a non-negative clock`() {
        val sample = FreeformHeartRateSampleMapper.toSample(
            sample = MeasureMessageSensor.MeasureData(
                bpm = 60,
                timestampMs = 1_699_999_990_000L,
            ),
            source = FreeformHeartRateSource.SAMSUNG_HEALTH,
            timeBase = timeBase,
            arrivalEpochMs = 1L,
            arrivalElapsedNanos = 2L,
            previousElapsedNanos = null,
        )

        assertTrue((sample?.elapsedRealtimeNanos ?: -1L) >= 0L)
    }
}
