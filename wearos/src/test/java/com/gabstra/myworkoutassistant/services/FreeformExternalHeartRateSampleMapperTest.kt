package com.gabstra.myworkoutassistant.services

import com.gabstra.myworkoutassistant.data.ExternalHrSample
import com.gabstra.myworkoutassistant.data.FreeformHeartRateSource
import com.gabstra.myworkoutassistant.shared.motion.MotionSampleSource
import com.gabstra.myworkoutassistant.shared.motion.MotionSensorType
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class FreeformExternalHeartRateSampleMapperTest {

    @Test
    fun `strap sample stores bpm in x using the arrival clock`() {
        val sample = FreeformExternalHeartRateSampleMapper.toSample(
            sample = ExternalHrSample(bpm = 74, rrMs = listOf(810, 820)),
            source = FreeformHeartRateSource.POLAR_BLE,
            arrivalEpochMs = 1_700_000_010_000L,
            arrivalElapsedNanos = 15_000_000_000L,
            previousElapsedNanos = null,
        )

        assertEquals(MotionSensorType.HEART_RATE, sample?.sensorType)
        assertEquals(1_700_000_010_000L, sample?.epochTimeMs)
        assertEquals(15_000_000_000L, sample?.elapsedRealtimeNanos)
        assertEquals(74f, sample?.x)
        assertEquals(0, sample?.accuracy)
        assertEquals(MotionSampleSource.POLAR_BLE, sample?.source)
    }

    @Test
    fun `implausible readings and non-increasing clocks are dropped`() {
        assertNull(
            FreeformExternalHeartRateSampleMapper.toSample(
                sample = ExternalHrSample(bpm = 0, rrMs = emptyList()),
                source = FreeformHeartRateSource.WHOOP_BLE,
                arrivalEpochMs = 1L,
                arrivalElapsedNanos = 2L,
                previousElapsedNanos = null,
            )
        )
        assertNull(
            FreeformExternalHeartRateSampleMapper.toSample(
                sample = ExternalHrSample(bpm = 74, rrMs = emptyList()),
                source = FreeformHeartRateSource.WHOOP_BLE,
                arrivalEpochMs = 1L,
                arrivalElapsedNanos = 2L,
                previousElapsedNanos = 2L,
            )
        )
    }
}
